"""解析编排器：文本 + 表格 + OCR → 版面排序 → 标题栈 → 契约 JSON。

模块职责：
- 输入预检：存在性、扩展名、加密、>28MB 预检告警；
- docId = fileMd5（文件内容 MD5，幂等：同文件两次解析输出一致）；
- 扫描页检测与 PaddleOCR 兜底（OCR 块归 paragraph）；
- 错误码映射：400（PARSE_UNSUPPORTED/PDF_ENCRYPTED/TABLE_PARSE_FAILED）不可重试，
  OCR_MODEL_MISSING 转 200 + scanned=true + blocks=[] + ocrError，其余 5xx 可重试；
- 输出契约 JSON：blockId 连续 b-001…，按 (pageNo, 阅读顺序) 排序。
"""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

import pdfplumber

from app.core.config import Settings, get_settings
from app.exceptions import OcrModelMissing, ParseUnsupportedError, PdfEncryptedError
from app.parsers.layout_parser import BlockCandidate, LayoutParser
from app.parsers.ocr_parser import OcrParser, detect_ocr_language
from app.parsers.table_parser import TableParser
from app.parsers.text_parser import Line, TextExtractor

logger = logging.getLogger(__name__)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


class ParsePipeline:
    """解析编排器：持有各解析器实例，run() 为进程池工作入口（模块级可 pickle）。"""

    def __init__(self, settings: Optional[Settings] = None):
        """构造。

        参数:
            settings: 配置实例；None 时取全局单例
        """
        self.settings = settings or get_settings()
        self.text_extractor = TextExtractor()
        self.table_parser = TableParser()
        self.layout_parser = LayoutParser(
            header_footer_margin_pt=self.settings.header_footer_margin_pt,
            short_text_max_len=self.settings.short_text_max_len,
            title_font_ratio=self.settings.title_font_ratio,
        )
        # OCR 引擎懒加载（按需实例化，避免未装 paddleocr 时启动报错）
        self.ocr_parser: Optional[OcrParser] = None

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------
    def run(self, file_path: str, source_file: Optional[str] = None,
            language: str = "auto") -> dict:
        """解析 PDF 文件为契约 JSON。

        参数:
            file_path: PDF 绝对路径（白名单校验由路由层完成）
            source_file: 原始文件名（可选）
            language: auto|zh|en（默认 auto，auto 按字符占比检测）
        返回:
            契约 JSON dict（ParseResult 结构）
        异常:
            ParseUnsupportedError: 文件不存在/非 PDF（400）
            PdfEncryptedError: 加密 PDF（400）
            TableParseError: 表格解析失败（400，由 TableParser 上抛）
            OcrModelMissing: OCR 模型缺失 → 已转为 200 响应返回（不向上抛）
        """
        path = Path(file_path)
        self._precheck(path)

        # docId = fileMd5（幂等性保证：同文件两次解析输出一致）
        doc_id = self._file_md5(path)
        source_name = source_file or path.name

        # HTML 分支（英文 10-K 语料，SEC EDGAR primary document 为 .htm）
        if path.suffix.lower() in (".htm", ".html"):
            return self._run_html(path, doc_id, source_name)

        lang = self._resolve_language(language, path)
        try:
            # 加密 PDF：pdfplumber 把 pdfminer 异常统一包装为 PdfminerException
            from pdfplumber.utils.exceptions import PdfminerException  # noqa: PLC0415
        except ImportError:  # pragma: no cover
            PdfminerException = ()
        try:
            pdf = pdfplumber.open(path)
        except Exception as exc:  # noqa: BLE001
            if _is_encryption_exception(exc, PdfminerException):
                raise PdfEncryptedError(f"PDF 已加密或禁止提取，拒绝解析: {path.name}") from exc
            raise
        try:
            # 加密检测补充：pdfminer PDFDocument.encryption 非空或不可提取 → PDF_ENCRYPTED
            doc = getattr(pdf, "doc", None)
            if doc is not None:
                encryption = getattr(doc, "encryption", None)
                if encryption is not None or not getattr(doc, "is_extractable", True):
                    raise PdfEncryptedError(f"PDF 已加密，拒绝解析: {path.name}")
            total_pages = len(pdf.pages)

            lines_by_page: Dict[int, List[Line]] = {}
            tables_by_page: Dict[int, list] = {}
            page_heights: Dict[int, float] = {}
            scanned_pages: List[int] = []
            ocr_lines: Dict[int, list] = {}

            # ---- 逐页：文本 + 表格 + 扫描页检测 ----
            for i, page in enumerate(pdf.pages, start=1):
                page_heights[i] = page.height
                lines = self.text_extractor.extract(page)
                char_count = sum(len(w["text"]) for w in
                                 page.extract_words(x_tolerance=2))
                if self._is_scanned_page(page, char_count):
                    scanned_pages.append(i)
                    lines_by_page[i] = []
                    continue
                lines_by_page[i] = lines
                # 表格解析独立于 OCR 开关（camelot 不可用时可整体降级跳过）
                tables = self.table_parser.parse(str(path), page, i)
                if tables:
                    tables_by_page[i] = tables

            # ---- 扫描页 OCR 兜底 ----
            ocr_confidence: Optional[float] = None
            ocr_error: Optional[str] = None
            if scanned_pages:
                try:
                    ocr_confidence = self._run_ocr(scanned_pages, pdf, lang, ocr_lines)
                except OcrModelMissing as exc:
                    # 契约：200 + scanned=true + blocks=[] + ocrError="OCR_MODEL_MISSING"
                    logger.warning("OCR 模型缺失，返回空结果: %s", exc)
                    return self._build_result(
                        doc_id, source_name, total_pages, scanned=True,
                        ocr_confidence=None, ocr_error="OCR_MODEL_MISSING", blocks=[],
                    )

            # ---- 版面组装：候选块 → 排序 → 标题栈 ----
            candidates = self.layout_parser.parse(lines_by_page, tables_by_page, page_heights)
            # OCR 识别行并入（扫描页无文本行，与文本块按页天然不冲突）
            for pno in sorted(ocr_lines):
                for ol in ocr_lines[pno]:
                    candidates.append(BlockCandidate(
                        page_no=pno, block_type="paragraph",
                        text=ol.text, bbox=ol.bbox,
                    ))
            ordered = self.layout_parser.sort(candidates)
            base_font = self._base_font_size(lines_by_page)
            self.layout_parser.assign_headings(ordered, base_font)

            # ---- blockId 连续编号 b-001… ----
            blocks = []
            for idx, c in enumerate(ordered, start=1):
                blocks.append({
                    "blockId": f"b-{idx:03d}",
                    "blockType": c.block_type,
                    "pageNo": c.page_no,
                    "text": c.text,
                    "tableMarkdown": c.table_markdown,
                    "headingPath": c.heading_path,
                    "bbox": c.bbox or {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0},
                })

            return self._build_result(
                doc_id, source_name, total_pages,
                scanned=bool(scanned_pages),
                ocr_confidence=ocr_confidence, ocr_error=ocr_error,
                blocks=blocks,
            )
        finally:
            pdf.close()

    # ------------------------------------------------------------------
    # HTML 分支（英文 10-K）
    # ------------------------------------------------------------------
    def _run_html(self, path: Path, doc_id: str, source_name: str) -> dict:
        """解析 HTML 年报（SEC 10-K primary document）为契约 JSON。

        参数:
            path: HTML 文件路径
            doc_id: 文件 MD5
            source_name: 源文件名
        返回:
            契约 JSON dict（blocks 结构与 PDF 管线一致，pageNo 固定 1）
        """
        from app.parsers.html_parser import HtmlParser  # noqa: PLC0415

        logger.info("HTML 分支解析: %s", path.name)
        result = HtmlParser().parse(str(path), source_name)
        result["docId"] = doc_id  # 填充 fileMd5（与 PDF 管线一致）
        return result

    # ------------------------------------------------------------------
    # 预检与工具
    # ------------------------------------------------------------------
    @staticmethod
    def _precheck(path: Path) -> None:
        """预检：文件存在、扩展名合法（.pdf/.htm/.html）；>28MB 仅告警不拒绝。"""
        if not path.is_file():
            raise ParseUnsupportedError(f"文件不存在: {path}")
        if path.suffix.lower() not in (".pdf", ".htm", ".html"):
            raise ParseUnsupportedError(f"仅支持 PDF/HTML 文件: {path.name}")
        size_mb = path.stat().st_size / 1024 / 1024
        if size_mb > 28.0:
            # 预检告警：单份 JSON 实测约 1.2MB，但超大文件仍可能触发 Java 侧超时/缓冲
            logger.warning("预检告警: %s 体积 %.1fMB > 28MB，解析耗时可能超限", path.name, size_mb)

    @staticmethod
    def _file_md5(path: Path) -> str:
        """分块计算文件 MD5（docId）。"""
        h = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def _is_scanned_page(self, page, char_count: int) -> bool:
        """扫描页判定：每页字符数 < 20 且图片数 > 0（设计稿）。"""
        return char_count < self.settings.ocr_scanned_char_threshold and len(page.images) > 0

    def _resolve_language(self, language: str, path: Path) -> str:
        """解析 OCR 语言：auto 按文档抽样文本字符占比检测（zh/en）。"""
        if language not in ("auto", "zh", "en"):
            language = self.settings.language or "auto"
        if language != "auto":
            return "ch" if language == "zh" else "en"
        # 抽样前 5 页文本做字符占比检测
        sample = []
        try:
            pdf = pdfplumber.open(path)
            try:
                for page in pdf.pages[:5]:
                    t = page.extract_text() or ""
                    sample.append(t)
                    if sum(len(_CJK_RE.findall(x)) for x in sample) > 200:
                        break
            finally:
                pdf.close()
        except Exception:  # noqa: BLE001
            logger.debug("语言检测抽样失败，默认 ch", exc_info=True)
        return detect_ocr_language("".join(sample))

    def _run_ocr(self, scanned_pages: List[int], pdf, lang: str,
                 ocr_lines: Dict[int, list]) -> Optional[float]:
        """对扫描页批量执行 OCR，返回平均置信度。

        参数:
            scanned_pages: 扫描页页码列表
            pdf: pdfplumber PDF 对象
            lang: 'ch'|'en'
            ocr_lines: 输出容器 {page_no: [OcrLine]}
        返回:
            平均置信度；无识别行返回 None
        异常:
            OcrModelMissing: 依赖/模型缺失
        """
        if not self.settings.ocr_enabled:
            # OCR 开关关闭：扫描页无识别结果
            logger.warning("OCR 已关闭，%d 个扫描页无识别结果", len(scanned_pages))
            return None
        if self.ocr_parser is None:
            self.ocr_parser = OcrParser(
                language=lang,
                use_gpu=self.settings.ocr_use_gpu,
                confidence_threshold=self.settings.ocr_confidence_threshold,
                render_resolution=self.settings.ocr_render_resolution,
            )
        confs: List[float] = []
        for pno in scanned_pages:
            lines = self.ocr_parser.run_page(pdf.pages[pno - 1], pno)
            ocr_lines[pno] = lines
            confs.extend(l.confidence for l in lines)
        return (sum(confs) / len(confs)) if confs else None

    @staticmethod
    def _base_font_size(lines_by_page: Dict[int, List[Line]]) -> float:
        """正文基准字号：全文档行字号中位数（对标题大字号稳健）。"""
        sizes = [ln.size for lines in lines_by_page.values() for ln in lines]
        if not sizes:
            return 10.0
        sizes.sort()
        return sizes[len(sizes) // 2]

    @staticmethod
    def _build_result(doc_id: str, source_file: str, total_pages: int,
                      scanned: bool, ocr_confidence: Optional[float],
                      ocr_error: Optional[str], blocks: list) -> dict:
        """组装契约 JSON（顶层九字段 + blocks）。"""
        return {
            "docId": doc_id,
            "sourceFile": source_file,
            "totalPages": total_pages,
            "version": "1.0",
            "scanned": scanned,
            "ocrConfidence": ocr_confidence,
            "ocrError": ocr_error,
            "blocks": blocks,
        }


def run_parse_job(file_path: str, source_file: Optional[str], language: str) -> dict:
    """进程池工作函数：构造 Pipeline 并运行（模块级可 pickle，供 ProcessPoolExecutor 调用）。

    参数:
        file_path: PDF 绝对路径
        source_file: 原始文件名（可选）
        language: auto|zh|en
    返回:
        契约 JSON dict
    """
    pipeline = ParsePipeline()
    return pipeline.run(file_path, source_file=source_file, language=language)


def _is_encryption_exception(exc: Exception, wrapper_type) -> bool:
    """判断打开 PDF 的异常是否为加密/权限相关（pdfplumber 包装的 pdfminer 异常）。

    参数:
        exc: 捕获的异常
        wrapper_type: PdfminerException 类型（导入失败时为 ()）
    返回:
        True 表示加密/禁止提取
    """
    # 原始异常类型名匹配 pdfminer 加密异常族
    if wrapper_type and isinstance(exc, wrapper_type) and exc.args:
        inner = exc.args[0]
        inner_name = type(inner).__name__ if inner is not None else ""
        if inner_name in ("PDFEncryptionError", "PDFPasswordIncorrect", "PDFTextExtractionNotAllowed"):
            return True
    # 消息关键字兜底
    msg = str(exc).lower()
    return any(k in msg for k in ("encrypt", "password", "extract"))
