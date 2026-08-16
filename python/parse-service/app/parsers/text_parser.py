"""文本与坐标提取器：基于 pdfplumber 从页面提取带坐标的文字行（Line）。

模块职责：
- extract_words(x_tolerance=2) 提取单词/词组并携带坐标；
- 按 top 聚类成行（同一视觉行的 words 合并），行内按 x0 升序；
- 双栏版面检测与阅读顺序还原（栏距>50pt 判分栏，栏内按 (top,x0) 重排）；
- 提供字号/加粗信息供版面模块做标题判定。

异常约定：pdfplumber 底层异常原样上抛，由编排层统一映射错误码。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional

# CJK 字符/标点范围：中文字、日文假名、全角标点、CJK 标点
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\u3400-\u4dbf\u3000-\u303f\uff00-\uffef]")
# 常见粗体/黑体字体名特征（中文"黑体/雅黑"、西文 Bold/Heavy/Black/Demi；
# 注意排除 MEDIUM：中等字重接近常规，不算加粗，否则财务数据行易误判标题）
_BOLD_RE = re.compile(r"BOLD|HEAVY|BLACK|DEMI|SEMIBOLD|HEI|YAHEI", re.IGNORECASE)
# 目录行页码判定：行内大间隙后的末尾纯数字（1-3 位页码）
_TOC_PAGE_RE = re.compile(r"^\d{1,3}$")
# 目录行判定：行内最大间隙（pt）阈值（目录行"标题 …… 页码"间的留白）
_TOC_GAP_PT = 30.0


@dataclass
class Line:
    """版面行：文本与坐标（pt，左上原点）、字号、加粗标记。

    属性:
        text: 行文本（CJK 边界不加空格拼接）
        x0/y0/x1/y1: 外接矩形（pt）
        size: 行内最大字号（标题判定用）
        bold: 行内是否存在加粗字（标题判定用）
        is_toc_entry: 目录行标记（行内大间隙+末尾页码），不参与标题判定
        words: 原始 word 列表（调试/扩展用）
    """

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    bold: bool
    is_toc_entry: bool = False
    words: List[dict] = field(default_factory=list)

    @property
    def height(self) -> float:
        """行高（pt）。"""
        return self.y1 - self.y0

    def to_bbox(self) -> dict:
        """转契约 bbox（左上原点，pt）。"""
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1}


def _needs_space(prev_char: str, cur_char: str) -> bool:
    """前后字符是否需要空格：任一方为 CJK 则不加，否则加（英文单词分隔）。"""
    if not prev_char or not cur_char:
        return False
    if _CJK_RE.search(prev_char) or _CJK_RE.search(cur_char):
        return False
    return True


class TextExtractor:
    """pdfplumber 文本行提取器（无共享可变状态，线程/进程安全）。"""

    def extract(self, page) -> List[Line]:
        """提取页面文本行，双栏时按阅读顺序还原。

        参数:
            page: pdfplumber Page 对象
        返回:
            按阅读顺序排序的 Line 列表；无文本返回 []
        异常:
            pdfplumber 底层异常原样上抛
        """
        words = page.extract_words(x_tolerance=2, keep_blank_chars=False, use_text_flow=False)
        if not words:
            return []
        base_size = self._page_base_size(page)
        columns = self._detect_columns(words)
        lines: List[Line] = []
        for col in columns:
            # 每栏内按 top 聚类成行，行内按 x0 升序 → 栏内阅读顺序
            lines.extend(self._cluster_lines(col, base_size))
        return lines

    # ------------------------------------------------------------------
    # 双栏检测
    # ------------------------------------------------------------------
    def _detect_columns(self, words: List[dict]) -> List[List[dict]]:
        """按 x 坐标检测双栏：相邻 word 中心间隙 > 列距阈值(50pt) 且两侧 word 数均 >= 4。

        参数:
            words: 页面 word 列表
        返回:
            分栏后的 word 组，如 [左栏, 右栏]；单栏返回 [words]
        """
        if len(words) < 8:
            return [words]
        centers = sorted((w["x0"] + w["x1"]) / 2.0 for w in words)
        gaps = [(centers[i + 1] - centers[i], (centers[i] + centers[i + 1]) / 2.0)
                for i in range(len(centers) - 1)]
        if not gaps:
            return [words]
        max_gap, mid = max(gaps, key=lambda g: g[0])
        if max_gap <= 50.0:  # 列距阈值 50pt（设计稿）
            return [words]
        left = [w for w in words if (w["x0"] + w["x1"]) / 2.0 < mid]
        right = [w for w in words if (w["x0"] + w["x1"]) / 2.0 >= mid]
        # 两侧文字量不足视为排版空白而非双栏
        if len(left) < 4 or len(right) < 4:
            return [words]
        return [left, right]

    # ------------------------------------------------------------------
    # 行聚类
    # ------------------------------------------------------------------
    def _cluster_lines(self, col_words: List[dict], base_size: float) -> List[Line]:
        """按 top 聚类成行：同一视觉行的 words 合并为 Line，行内按 x0 升序。

        参数:
            col_words: 单栏内 words（未排序）
            base_size: 全局正文基准字号，用于聚类阈值
        返回:
            Line 列表（top 升序）
        """
        ordered = sorted(col_words, key=lambda w: (w["top"], w["x0"]))
        groups: List[List[dict]] = []
        for w in ordered:
            threshold = max(4.0, (w.get("size") or base_size or 10.0) * 0.6)
            if groups and abs(w["top"] - groups[-1][0]["top"]) <= threshold:
                groups[-1].append(w)
            else:
                groups.append([w])
        lines: List[Line] = []
        for group in groups:
            gwords = sorted(group, key=lambda w: w["x0"])
            text = self._join_words(gwords)
            if not text:
                continue
            lines.append(Line(
                text=text,
                x0=min(w["x0"] for w in gwords),
                y0=min(w["top"] for w in gwords),
                x1=max(w["x1"] for w in gwords),
                y1=max(w["bottom"] for w in gwords),
                size=max(w.get("size") or 0.0 for w in gwords),
                bold=any(self._word_bold(w) for w in gwords),
                is_toc_entry=self._is_toc_entry(gwords),
                words=gwords,
            ))
        return lines

    @staticmethod
    def _is_toc_entry(gwords: List[dict]) -> bool:
        """目录行判定：行内存在 >30pt 大间隙 且 末尾 word 为 1-3 位纯数字（页码）。

        年报目录行形态为"标题文本 …… 页码"，正文标题行尾无页码；
        通过大间隙+页码特征把目录行排除出标题判定，避免污染 headingPath。
        """
        if len(gwords) < 2:
            return False
        last_text = gwords[-1]["text"].strip()
        if not _TOC_PAGE_RE.match(last_text):
            return False
        for i in range(1, len(gwords)):
            gap = gwords[i]["x0"] - gwords[i - 1]["x1"]
            if gap > _TOC_GAP_PT:
                return True
        return False

    @staticmethod
    def _join_words(words: List[dict]) -> str:
        """智能拼接 word 文本：CJK 与 CJK/CJK 与标点之间不加空格，其余加空格。

        中文年报中 pdfplumber 常把每个字拆成独立 word，直接 join(' ') 会产生大量
        噪音空格，影响标题模式匹配；本方法按字符类别决定分隔符。
        """
        parts: List[str] = []
        for w in words:
            t = w["text"]
            if parts and _needs_space(parts[-1][-1] if parts[-1] else "", t[0] if t else ""):
                parts.append(" ")
            parts.append(t)
        return "".join(parts).strip()

    @staticmethod
    def _word_bold(w: dict) -> bool:
        """按字体名判断加粗（中文黑体/雅黑/粗体、西文 Bold 等）。"""
        fontname = w.get("fontname") or ""
        return bool(_BOLD_RE.search(fontname))

    @staticmethod
    def _page_base_size(page) -> float:
        """页面众数字号作为该页正文基准字号（用于行聚类阈值）。"""
        sizes = Counter(c.get("size", 0.0) for c in page.chars if c.get("size"))
        if not sizes:
            return 10.0
        return sizes.most_common(1)[0][0]
