"""版面解析器：阅读顺序排序、标题判定、headingPath 栈式生成、页眉页脚剔除。

模块职责：
- 文本行/表格块按 (pageNo, top, left) 排序（同页重叠时"先整体后内部"）；
- 标题判定放宽三条件取或：字号>正文基准*1.3 / 加粗 / 独立行短文本匹配章节模式
  （正则兼容"第X章/节/部分/篇""1.1""1、""（一）"，与 B 侧 levelOf 覆盖对齐）；
- 栈式生成 headingPath：更深 push、同级/浅级先 pop 再 push，空栈保护；
- 页眉页脚剔除：y<50 或 y>页高-50 的短文本。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.parsers.table_parser import TableResult
from app.parsers.text_parser import Line

# 章节模式：第X章/节/篇/部分/卷、1、/1.1/1.1.1、（一）、一、
_TITLE_PATTERNS = [
    re.compile(r"^第[一二三四五六七八九十百零0-9]+[章节篇部分卷]"),
    re.compile(r"^\d+(\.\d+)*[、．.．]"),
    re.compile(r"^[（(][一二三四五六七八九十]+[）)]"),
    re.compile(r"^[一二三四五六七八九十]+[、]"),
]
# 标题文本长度上限（过长文本不视为标题，防正文误判）
_TITLE_MAX_LEN = 60
# 标题文本须含字母或汉字（排除纯数字/百分号等财务数据行，如"5.33%"）
_HAS_TEXT_RE = re.compile(r"[A-Za-z\u4e00-\u9fff]")


@dataclass
class BlockCandidate:
    """解析块中间表示：文本/表格统一载体，供标题栈与 blockId 编号使用。

    属性:
        page_no: 1 基页码
        block_type: paragraph|table|header|footer
        text: 文本内容（table 块为空）
        table_markdown: 表格 Markdown（非 table 块为空串）
        bbox: 外接矩形（pt，左上原点）
        size: 字号（标题判定用）
        bold: 加粗标记（标题判定用）
        heading_path: 标题全路径（"/" 分隔），由 assign_headings 填充
    """

    page_no: int
    block_type: str
    text: str
    table_markdown: str = ""
    bbox: Optional[dict] = None
    size: float = 0.0
    bold: bool = False
    toc_entry: bool = False
    heading_path: str = ""


class LayoutParser:
    """版面组装与标题层级解析器。"""

    def __init__(self, header_footer_margin_pt: float = 50.0,
                 short_text_max_len: int = 50, title_font_ratio: float = 1.3):
        """构造。

        参数:
            header_footer_margin_pt: 页眉页脚判定边距（pt）
            short_text_max_len: 页眉页脚判定的文本长度上限
            title_font_ratio: 标题字号判定比例（>正文基准*该值）
        """
        self.header_footer_margin_pt = header_footer_margin_pt
        self.short_text_max_len = short_text_max_len
        self.title_font_ratio = title_font_ratio

    def parse(self, lines_by_page: Dict[int, List[Line]],
              tables_by_page: Dict[int, List[TableResult]],
              page_heights: Dict[int, float]) -> List[BlockCandidate]:
        """组装候选块：剔除页眉页脚，文本/表格统一为 BlockCandidate。

        参数:
            lines_by_page: {page_no: [Line]}
            tables_by_page: {page_no: [TableResult]}
            page_heights: {page_no: 页面高度(pt)}
        返回:
            未排序的 BlockCandidate 列表（页眉页脚已剔除）
        """
        candidates: List[BlockCandidate] = []
        for page_no in sorted(lines_by_page):
            height = page_heights.get(page_no, 842.0)
            for line in lines_by_page.get(page_no, []):
                if self._is_header_footer(line, height):
                    continue  # 页眉页脚剔除，不进入 blocks
                candidates.append(BlockCandidate(
                    page_no=page_no,
                    block_type="paragraph",
                    text=line.text,
                    bbox=line.to_bbox(),
                    size=line.size,
                    bold=line.bold,
                    toc_entry=line.is_toc_entry,
                ))
            for table in tables_by_page.get(page_no, []):
                md = table.to_markdown()
                candidates.append(BlockCandidate(
                    page_no=page_no,
                    block_type="table",
                    text="",
                    table_markdown=md,
                    # pdfplumber 降级提取无 bbox（页面级）：兜底 0 坐标，避免 sort 崩溃
                    bbox=table.bbox or {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0},
                ))
        return candidates

    def assign_headings(self, candidates: List[BlockCandidate], base_font_size: float) -> None:
        """栈式生成 headingPath（就地修改 candidates）。

        规则：
        - 标题判定：字号>基准*1.3 或 加粗或 章节模式正则（三条件取或）；
        - 有明确级别的标题（章节模式）：栈深>=级别先 pop 再 push（同级/浅级替换）；
        - 无明确级别的标题（字号/加粗）：视为同级，替换栈顶保持深度；
        - 空栈保护；正文块 heading_path = 当前栈内容（空栈为 ""）。

        参数:
            candidates: 按阅读顺序排序的候选块（parse 后需先 sort）
            base_font_size: 全文档正文基准字号（中位数）
        返回:
            None（就地修改）
        """
        stack: List[str] = []
        for c in candidates:
            if self._is_heading(c, base_font_size):
                level = self._detect_level(c.text)
                title = _normalize_title(c.text)
                if level is None:
                    # 字号/加粗类标题：视为同级 → 替换栈顶保持深度
                    if stack:
                        stack.pop()
                    stack.append(title)
                else:
                    # 更深 push；同级/浅级先 pop 再 push
                    while stack and len(stack) >= level:
                        stack.pop()
                    stack.append(title)
                c.heading_path = "/".join(stack)
            else:
                c.heading_path = "/".join(stack)  # 空栈 → ""
        return None

    def sort(self, candidates: List[BlockCandidate]) -> List[BlockCandidate]:
        """按 (pageNo, top, left) 排序；同页重叠时"先整体后内部"。

        参数:
            candidates: 候选块列表
        返回:
            排序后的新列表
        """
        ordered = sorted(candidates, key=lambda c: (c.page_no, c.bbox["y0"], c.bbox["x0"]))
        # 重叠调整：若后块 bbox 包含前块（后块是整体），交换使其在前；
        # 块数量级小（单文档数百块），O(n^2) 冒泡足够
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                a, b = ordered[i], ordered[j]
                if a.page_no != b.page_no:
                    continue
                if _contains(b.bbox, a.bbox):  # b 包含 a：b(整体) 应在前
                    ordered[i], ordered[j] = ordered[j], ordered[i]
        return ordered

    # ------------------------------------------------------------------
    # 页眉页脚
    # ------------------------------------------------------------------
    def _is_header_footer(self, line: Line, page_height: float) -> bool:
        """页眉页脚判定：y<边距 或 y>页高-边距 的短文本且非标题模式。

        参数:
            line: 待判定行
            page_height: 页面高度(pt)
        返回:
            True 表示应剔除
        """
        text = line.text.strip()
        if not text:
            return True
        near_top = line.y0 < self.header_footer_margin_pt
        near_bottom = line.y1 > page_height - self.header_footer_margin_pt
        if (near_top or near_bottom) and len(text) < self.short_text_max_len:
            if not self._is_title_pattern(text):
                return True
        return False

    # ------------------------------------------------------------------
    # 标题判定
    # ------------------------------------------------------------------
    def _is_heading(self, candidate: BlockCandidate, base_font_size: float) -> bool:
        """标题判定：字号>基准*1.3 或 加粗 或 章节模式（三条件取或，设计稿放宽口径）。

        附加约束：目录行（行尾页码）、过长文本、纯数字/百分号行（如财务数据）
        不判标题，避免污染 headingPath。
        """
        text = candidate.text.strip()
        if not text or len(text) > _TITLE_MAX_LEN:
            return False
        if candidate.toc_entry:
            return False
        if not _HAS_TEXT_RE.search(text):
            return False
        if base_font_size > 0 and candidate.size > base_font_size * self.title_font_ratio:
            return True
        if candidate.bold:
            return True
        return self._is_title_pattern(text)

    @staticmethod
    def _is_title_pattern(text: str) -> bool:
        """章节模式正则匹配（"第X章/节/部分/篇""1.1""1、""（一）""一、"）。"""
        return any(p.search(text) for p in _TITLE_PATTERNS)

    @staticmethod
    def _detect_level(text: str) -> Optional[int]:
        """按章节模式推断标题级别；字号/加粗类标题返回 None（栈式同级处理）。

        年报通用层级（深浅依次）：
        - "第X章/节/篇/部分" → 1
        - "一、" → 2
        - "（一）" / "1、" / "1." → 3（两类编号体系同级，避免互相误嵌套）
        - "1.1" → 4、"1.1.1" → 5（点分段递增）
        - "（1）" → 4
        """
        if re.match(r"^第[一二三四五六七八九十百零0-9]+[章节篇部分卷]", text):
            return 1
        if re.match(r"^[一二三四五六七八九十]+[、]", text):
            return 2
        if re.match(r"^[（(][一二三四五六七八九十]+[）)]", text):
            return 3
        if re.match(r"^[（(]\d+[）)]", text):
            return 4
        m = re.match(r"^(\d+)(\.\d+)*[、．.]", text)
        if m:
            # 段数：1、→3；1.1→4；1.1.1→5（保证深于中文编号"一、"2 级）
            segments = m.group(0).rstrip("、．.").split(".")
            return 3 + len(segments) - 1
        return None


def _normalize_title(text: str) -> str:
    """标题文本规整：去首尾空白、压缩内部空白（保留序号与正文）。"""
    return re.sub(r"\s+", " ", text).strip()


def _contains(outer: dict, inner: dict) -> bool:
    """outer bbox 是否完全包含 inner bbox（先整体后内部排序用）。"""
    return (outer["x0"] <= inner["x0"] and outer["y0"] <= inner["y0"]
            and outer["x1"] >= inner["x1"] and outer["y1"] >= inner["y1"])
