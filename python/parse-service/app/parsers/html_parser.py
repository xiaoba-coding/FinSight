"""HTML 年报解析器（英文 10-K 语料，SEC EDGAR primary document 为 .htm）。

SEC EDGAR 上无官方 10-K PDF（primary document 均为 HTML），故解析服务需支持 HTML 分支：
- 文本：用标准库 html.parser 提取正文（跳过 script/style），标题 h1-h6 生成 headingPath；
- 表格：检测 <table>，按 <tr>/<td>/<th> 还原行列，输出与 PDF 表格一致的 Markdown；
- 输出 blocks 结构与 PDF 管线完全一致（blockType/headingPath/tableMarkdown/text），
  供 Java 侧 HierarchicalChunker 统一消费（pageNo 固定 1，HTML 无物理页）。

不依赖 bs4/lxml（沙箱不可装），仅用 Python 标准库。
"""
from __future__ import annotations

import logging
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# 标题标签 → 层级映射（h1 最深，h6 最浅；headingPath 用 / 分隔）
_HEADING_LEVEL = {"h1": 1, "h2": 1, "h3": 2, "h4": 2, "h5": 3, "h6": 3}

# 页眉/页脚噪声模式（SEC 文件常见页眉行）
_NOISE_PATTERNS = [
    re.compile(r"^\s*United States Securities and Exchange Commission\s*$", re.I),
    re.compile(r"^\s*Washington,?\s*D\.?C\.?\s*\d{5}\s*$"),
    re.compile(r"^\s*FORM 10-K\s*$", re.I),
    re.compile(r"^\s*Table of Contents\s*$", re.I),
]


class _HtmlExtractor(HTMLParser):
    """HTML 文本/表格提取器：收集段落文本、标题与表格结构。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: List[str] = []       # 正文段落（含 headingPath 标注）
        self.heading_stack: List[int] = []    # 当前标题层级栈
        self.current_heading_path: str = ""   # 当前 headingPath（/ 分隔）
        self._in_script_style = False
        self._text_buf: List[str] = []        # 当前文本缓冲
        self._in_table = False
        self._current_row: List[str] = []
        self._current_cell: List[str] = []
        self.tables: List[List[List[str]]] = []  # 表格集合 [[行[列]]]

    def handle_starttag(self, tag: str, attrs) -> None:
        """进入标签：script/style 跳过；标题入栈；表格/行/单元格开始。"""
        if tag in ("script", "style", "head"):
            self._in_script_style = True
        if tag in _HEADING_LEVEL:
            self._flush_paragraph()
            level = _HEADING_LEVEL[tag]
            # 标题栈：更深压入，同级/更浅弹出
            while self.heading_stack and self.heading_stack[-1] >= level:
                self.heading_stack.pop()
            self.heading_stack.append(level)
        if tag == "table":
            self._in_table = True
            self.tables.append([])
        if self._in_table and tag == "tr":
            self.tables[-1].append([])
            self._current_row = self.tables[-1][-1]
        if self._in_table and tag in ("td", "th"):
            self._current_cell = []

    def handle_endtag(self, tag: str) -> None:
        """退出标签：恢复文本收集；标题出栈；块级标签冲刷段落；单元格/行/表格收尾。"""
        if tag in ("script", "style", "head"):
            self._in_script_style = False
        if tag in _HEADING_LEVEL:
            self._flush_paragraph()
            if self.heading_stack:
                self.heading_stack.pop()
        # 块级标签（p/div/li/br）：冲刷当前文本缓冲为段落（SEC 10-K 正文用 <p>/<div> 而非 h 标签）
        if tag in ("p", "div", "li", "br"):
            self._flush_paragraph()
        if self._in_table and tag in ("td", "th"):
            cell_text = " ".join("".join(self._current_cell).split())
            self._current_row.append(cell_text)
        if self._in_table and tag == "tr":
            self._current_row = []
        if tag == "table":
            self._in_table = False
            # 丢弃只有 1 行的表格（单行/空表）
            if len(self.tables[-1]) < 2:
                self.tables.pop()

    def handle_data(self, data: str) -> None:
        """收集文本：表格内进单元格缓冲，表格外进段落缓冲。"""
        if self._in_script_style:
            return
        if self._in_table:
            self._current_cell.append(data)
        else:
            self._text_buf.append(data)

    def _flush_paragraph(self) -> None:
        """将当前文本缓冲作为段落归档（带 headingPath 与段落文本）。"""
        text = " ".join("".join(self._text_buf).split())
        self._text_buf = []
        if not text:
            return
        # 过滤噪声页眉
        for pat in _NOISE_PATTERNS:
            if pat.match(text):
                return
        self.paragraphs.append((self.current_heading_path, text))


class HtmlParser:
    """HTML 年报解析器：输出与 PDF 管线一致的 blocks 结构。"""

    def parse(self, html_path: str, source_file: Optional[str] = None) -> dict:
        """解析 HTML 年报为契约 blocks。

        参数:
            html_path: HTML 文件路径
            source_file: 源文件名（用于 docId 之外的信息）
        返回:
            {docId, sourceFile, totalPages, version, scanned, ocrConfidence, ocrError, blocks}
        """
        raw = Path(html_path).read_bytes()
        # 编码探测：UTF-8 优先，失败回退 GBK/ISO-8859-1（SEC 10-K 多为 UTF-8/ASCII）
        for enc in ("utf-8", "gbk", "iso-8859-1"):
            try:
                html_text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            html_text = raw.decode("utf-8", errors="replace")

        extractor = _HtmlExtractor()
        extractor.feed(html_text)

        blocks: List[dict] = []
        block_seq = 1
        # 1) 标题/正文段落 → paragraph 块（headingPath 继承当前标题）
        for heading_path, text in extractor.paragraphs:
            blocks.append({
                "blockId": f"b-{block_seq:03d}",
                "blockType": "paragraph",
                "pageNo": 1,
                "text": text,
                "tableMarkdown": "",
                "headingPath": heading_path,
                "bbox": {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0},
            })
            block_seq += 1

        # 2) 表格 → table 块（表头判定：首行非数值占比 > 0.6，与 PDF 管线一致）
        for raw_table in extractor.tables:
            rows = [[(c or "") for c in row] for row in raw_table if any(row)]
            if len(rows) < 2:
                continue
            max_cols = max(len(r) for r in rows)
            rows = [list(r) + [""] * (max_cols - len(r)) for r in rows]
            header = self._is_header_row(rows[0])
            md_lines: List[str] = []
            for i, row in enumerate(rows):
                md_lines.append("| " + " | ".join(c.strip() for c in row) + " |")
                if header and i == 0:
                    md_lines.append("|" + "|".join(["---"] * max_cols) + "|")
            blocks.append({
                "blockId": f"b-{block_seq:03d}",
                "blockType": "table",
                "pageNo": 1,
                "text": "",
                "tableMarkdown": "\n".join(md_lines),
                "headingPath": "",
                "bbox": {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0},
            })
            block_seq += 1

        return {
            "docId": "",  # 由上层按 fileMd5 填充（与 PDF 管线一致）
            "sourceFile": source_file or Path(html_path).name,
            "totalPages": 1,
            "version": "1.0",
            "scanned": False,
            "ocrConfidence": None,
            "ocrError": None,
            "blocks": blocks,
        }

    @staticmethod
    def _is_header_row(row: List[str]) -> bool:
        """表头判定：首行非数值单元格占比 > 0.6（与 PDF 表格管线一致）。"""
        cells = [c for c in row if c.strip()]
        if not cells:
            return False
        numeric = sum(1 for c in cells if re.fullmatch(r"[-+−]?[\d,，]+(\.\d+)?[%％]?", c.strip()))
        return (len(cells) - numeric) / len(cells) > 0.6
