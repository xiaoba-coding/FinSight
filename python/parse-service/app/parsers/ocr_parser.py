"""OCR 兜底解析器：扫描页检测 + PaddleOCR 识别，结果按 (y,x) 排序重组行。

模块职责：
- 扫描页检测：每页字符数 < 20 且图片数 > 0（设计稿阈值）；
- 按 language 选择模型（zh→lang='ch'、en→lang='en'、auto→字符占比检测）；
- 置信度 < 阈值(0.6)的识别行丢弃，按 box(y,x) 排序重组行，bbox 取外接矩形；
- paddleocr 依赖/模型缺失抛 OcrModelMissing 信号，由上层转
  200 + scanned=true + blocks=[] + ocrError="OCR_MODEL_MISSING"。
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
from dataclasses import dataclass
from typing import List, Optional, Tuple

from app.exceptions import OcrModelMissing

logger = logging.getLogger(__name__)

# ---- paddleocr 可选导入：缺失时抛 OcrModelMissing（不阻塞服务启动） ----
try:
    from paddleocr import PaddleOCR  # type: ignore

    _PADDLE_AVAILABLE = True
    _PADDLE_IMPORT_ERROR: Optional[str] = None
except Exception as exc:  # noqa: BLE001
    _PADDLE_AVAILABLE = False
    _PADDLE_IMPORT_ERROR = str(exc)
    logger.warning("paddleocr 导入失败，OCR 兜底禁用: %s", exc)

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")


@dataclass
class OcrLine:
    """单条 OCR 识别行。

    属性:
        text: 识别文本
        bbox: 外接矩形（pt 比例坐标，左上原点）
        confidence: 置信度 0-1
    """

    text: str
    bbox: dict
    confidence: float


class OcrParser:
    """PaddleOCR 封装（引擎懒加载，跨页复用）。"""

    def __init__(self, language: str = "ch", use_gpu: bool = False,
                 confidence_threshold: float = 0.6, render_resolution: int = 200):
        """构造。

        参数:
            language: OCR 语言 'ch'|'en'（auto 由调用方解析后传入）
            use_gpu: 是否使用 GPU
            confidence_threshold: 置信度阈值，低于则丢弃
            render_resolution: PDF 页渲染 dpi
        """
        self.language = language
        self.use_gpu = use_gpu
        self.confidence_threshold = confidence_threshold
        self.render_resolution = render_resolution
        self._engine = None  # 懒加载

    # ------------------------------------------------------------------
    # 引擎
    # ------------------------------------------------------------------
    def _get_engine(self):
        """懒加载 PaddleOCR 引擎；依赖/模型缺失抛 OcrModelMissing。"""
        if self._engine is not None:
            return self._engine
        if not _PADDLE_AVAILABLE:
            raise OcrModelMissing(f"paddleocr 未安装: {_PADDLE_IMPORT_ERROR}")
        try:
            # 首次使用会联网下载模型，离线环境抛异常归 OcrModelMissing
            self._engine = PaddleOCR(
                use_angle_cls=True, lang=self.language,
                use_gpu=self.use_gpu, show_log=False,
            )
        except Exception as exc:  # noqa: BLE001
            raise OcrModelMissing(f"PaddleOCR 初始化/模型下载失败: {exc}") from exc
        return self._engine

    # ------------------------------------------------------------------
    # 单页 OCR
    # ------------------------------------------------------------------
    def run_page(self, page, page_no: int) -> List[OcrLine]:
        """对单页执行 OCR。

        参数:
            page: pdfplumber Page 对象（渲染为位图供 OCR）
            page_no: 1 基页码（仅日志）
        返回:
            按 (y,x) 排序的 OcrLine 列表；无识别结果返回 []
        异常:
            OcrModelMissing: 依赖/模型缺失
            OSError: 渲染/临时文件异常（上层按内部错误 500 处理）
        """
        engine = self._get_engine()
        # 渲染页面为位图（pypdfium2 支撑，pdfplumber 0.11 自带）
        img = page.to_image(resolution=self.render_resolution)
        fd, tmp_path = tempfile.mkstemp(suffix=".png", prefix=f"ocr_p{page_no}_")
        os.close(fd)
        try:
            img.save(tmp_path)
            result = engine.ocr(tmp_path, cls=True)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        items = self._extract_results(result)
        lines: List[OcrLine] = []
        for text, conf, box in items:
            if conf < self.confidence_threshold:
                continue  # 低置信度丢弃
            lines.append(OcrLine(text=text, bbox=self._box_to_bbox(box), confidence=conf))
        # 按 (y, x) 排序重组行：先上后下，同行先左后右
        lines.sort(key=lambda l: (l.bbox["y0"], l.bbox["x0"]))
        logger.debug("第 %d 页 OCR 识别 %d 行", page_no, len(lines))
        return lines

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_results(result) -> List[Tuple[str, float, list]]:
        """兼容 paddleocr 2.x/3.x 输出，提取 [(text, confidence, box)] 列表。

        2.x: result = [[ [box, (text, conf)], ... ]]（外层按页）
        3.x: result = [[ [box, {'text':..,'confidence':..}], ... ]]
        """
        out: List[Tuple[str, float, list]] = []
        pages = result if isinstance(result, (list, tuple)) else []
        for page_res in pages:
            for item in page_res or []:
                if not isinstance(item, (list, tuple)) or len(item) < 2:
                    continue
                box, info = item[0], item[1]
                if isinstance(info, (tuple, list)):
                    text, conf = str(info[0]), float(info[1])
                elif isinstance(info, dict):
                    text = str(info.get("text", ""))
                    conf = float(info.get("confidence", info.get("score", 0.0)))
                else:
                    continue
                if text.strip():
                    out.append((text, conf, box))
        return out

    @staticmethod
    def _box_to_bbox(box) -> dict:
        """OCR 四点 box 转外接矩形 dict（左上原点）。"""
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        return {"x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys)}


def detect_ocr_language(sample_text: str) -> str:
    """按字符占比检测语言：auto → 'ch'|'en'；无有效文本默认 'ch'。

    参数:
        sample_text: 文档抽样文本（可来自非扫描页）
    返回:
        'ch' 或 'en'
    """
    if not sample_text:
        return "ch"
    cjk = len(_CJK_CHAR_RE.findall(sample_text))
    ascii_letters = len(_ASCII_LETTER_RE.findall(sample_text))
    return "ch" if cjk >= ascii_letters else "en"
