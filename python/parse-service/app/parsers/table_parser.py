"""表格解析器：Camelot lattice 优先、stream 兜底，输出 Markdown 表格。

模块职责：
- 页内表格候选预筛（线条/矩形/数字行数量），避免对纯文本页跑 stream 误判；
- lattice 解析优先，rows==0 自动降级 stream(edge_tol=200)；
- 表头判定：首行非数值占比 > 0.6（设计稿）；
- 合并单元格（rowspan/colspan）元数据尽力提取，失败不影响 Markdown 输出；
- Markdown 序列化：每行 | 数量一致，保证 tableMarkdown 非空。

降级说明：camelot 未安装/导入失败时本模块整体禁用（日志告警），解析流程继续，
表格块缺失但文本解析不受影响（验收允许依赖缺失时降级）。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from app.exceptions import TableParseError

logger = logging.getLogger(__name__)

# ---- camelot 可选导入：安装失败降级，不阻塞服务启动 ----
try:
    import camelot  # type: ignore

    CAMELOT_AVAILABLE = True
    CAMELOT_IMPORT_ERROR: Optional[str] = None
except Exception as exc:  # noqa: BLE001
    CAMELOT_AVAILABLE = False
    CAMELOT_IMPORT_ERROR = str(exc)
    logger.warning("camelot 导入失败，表格解析降级为禁用: %s", exc)

# 数值单元格匹配：千分位/小数/百分号/括号负值/财务破折号缺失值
_NUM_RE = re.compile(r"^[-+−]?[\(（]?[\d,，]+(\.\d+)?[%％]?[\)）]?$|^[—－-]+$")


@dataclass
class TableResult:
    """单张表格的还原结果。

    属性:
        rows: 二维单元格数据（已统一列数）
        header_row: 是否判定有表头（首行非数值占比>0.6）
        header_row_index: 表头所在行号（0 基），无表头为 -1
        merged_cells: 合并单元格元数据 [{row,col,rowspan,colspan,text}]
        bbox: 表格外接矩形（pt，左上原点）
        flavor: lattice|stream
        page_no: 1 基页码
    """

    rows: List[List[str]] = field(default_factory=list)
    header_row: bool = False
    header_row_index: int = -1
    merged_cells: List[dict] = field(default_factory=list)
    bbox: Optional[dict] = None
    flavor: str = "lattice"
    page_no: int = 0

    def to_markdown(self) -> str:
        """序列化为 Markdown 表格：表头行后插分隔行，每行 | 数量一致。

        返回:
            Markdown 表格文本；rows 为空返回 ""
        """
        if not self.rows:
            return ""
        max_cols = max(len(r) for r in self.rows)
        norm = [list(r) + [""] * (max_cols - len(r)) for r in self.rows]
        lines: List[str] = []
        for i, row in enumerate(norm):
            cells = [_clean_cell(c) for c in row]
            lines.append("| " + " | ".join(cells) + " |")
            if self.header_row and i == self.header_row_index:
                lines.append("|" + "|".join(["---"] * max_cols) + "|")
        return "\n".join(lines)


def _clean_cell(cell: str) -> str:
    """清理单元格：去换行/空白，规整空格。"""
    return re.sub(r"\s+", " ", cell or "").strip()


def _is_numeric(cell: str) -> bool:
    """判断单元格是否为数值/财务占位符（表头判定用）。"""
    t = cell.strip()
    return bool(t) and bool(_NUM_RE.match(t))


class TableParser:
    """Camelot 表格解析器（lattice 优先、stream 兜底）。"""

    # stream 兜底预筛阈值：页面文本行数与数字行数下限，降低纯文本页误判
    STREAM_MIN_WORDS = 30
    STREAM_MIN_DIGIT_LINES = 3

    def parse(self, pdf_path: str, page, page_no: int) -> List[TableResult]:
        """解析单页表格。

        参数:
            pdf_path: PDF 文件路径（camelot 需要文件路径）
            page: pdfplumber Page 对象（用于候选预筛）
            page_no: 1 基页码
        返回:
            TableResult 列表；无候选/无表格返回 []
        异常:
            TableParseError: camelot 解析异常（契约 400 TABLE_PARSE_FAILED）
        """
        if not CAMELOT_AVAILABLE:
            # 降级：camelot 不可用时用 pdfplumber.extract_tables 提取（线框表格基础还原）
            logger.debug("camelot 不可用，使用 pdfplumber 降级提取第 %d 页表格", page_no)
            return self._parse_with_pdfplumber(page, page_no)
        if not self._has_table_candidates(page):
            return []

        results: List[TableResult] = []
        # 1) lattice 优先（有线表格）
        try:
            tables = camelot.read_pdf(
                pdf_path, pages=str(page_no), flavor="lattice",
                suppress_stdout=True,
            )
            if tables.n > 0:
                results.extend(self._convert(tables, page_no, "lattice"))
        except Exception as exc:  # noqa: BLE001
            raise TableParseError(f"lattice 解析第 {page_no} 页失败: {exc}") from exc

        # 2) rows==0 自动退 stream（无边框表格，edge_tol=200；camelot 2.x 可能不支持该参数）
        if not results:
            try:
                tables = camelot.read_pdf(
                    pdf_path, pages=str(page_no), flavor="stream",
                    edge_tol=200, suppress_stdout=True,
                )
            except TypeError:
                # camelot 2.x 移除 edge_tol：去掉重试
                tables = camelot.read_pdf(
                    pdf_path, pages=str(page_no), flavor="stream",
                    suppress_stdout=True,
                )
            try:
                if tables.n > 0:
                    results.extend(self._convert(tables, page_no, "stream"))
            except Exception as exc:  # noqa: BLE001
                raise TableParseError(f"stream 解析第 {page_no} 页失败: {exc}") from exc

        # 3) camelot 两模式均无有效表格：pdfplumber 兜底（跨页报表/复杂线框场景）
        if not results:
            logger.debug("camelot 无结果，pdfplumber 兜底第 %d 页", page_no)
            results = self._parse_with_pdfplumber(page, page_no)
        return results

    # ------------------------------------------------------------------
    # pdfplumber 降级表格提取（camelot 不可用时启用）
    # ------------------------------------------------------------------
    def _parse_with_pdfplumber(self, page, page_no: int) -> List[TableResult]:
        """用 pdfplumber.extract_tables 提取表格（线框表格基础还原）。

        年报三大报表通常带边框线，pdfplumber 的线检测可还原行列；
        效果弱于 camelot lattice，但保证 M1 表格块可用（M4 解析评测对比）。

        参数:
            page: pdfplumber Page 对象
            page_no: 1 基页码
        返回:
            TableResult 列表；无表格返回 []
        """
        try:
            raw_tables = page.extract_tables()
        except Exception as exc:  # noqa: BLE001
            logger.warning("pdfplumber 表格提取失败，第 %d 页: %s", page_no, exc)
            return []
        results: List[TableResult] = []
        for raw in raw_tables:
            # raw: List[List[str]]，行=页表行，列=单元格
            rows = [[cell or "" for cell in row] for row in raw if any(row)]
            if len(rows) < 2:  # 单行/空表丢弃
                continue
            max_cols = max(len(r) for r in rows)
            rows = [list(r) + [""] * (max_cols - len(r)) for r in rows]
            header = self._is_header_row(rows[0])
            results.append(TableResult(
                rows=rows,
                header_row=header,
                header_row_index=0 if header else -1,
                merged_cells=[],  # pdfplumber 不提供合并单元格元数据
                bbox=None,        # 页面级，交由 layout 阶段按块定位
                flavor="pdfplumber",
                page_no=page_no,
            ))
        return results

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    def _has_table_candidates(self, page) -> bool:
        """表格候选预筛：有表格线（lattice）或有较多数字行（stream 候选）。

        年报财务表格通常带边框线（lattice 命中）；无边框表依赖数字行密度（stream）。
        预筛避免对纯文本页执行 stream 产生整页误判表格。
        """
        n_lines = len(page.lines)
        n_rects = len(page.rects)
        words = page.extract_words(x_tolerance=2)
        if not words:
            return False
        digit_lines = sum(1 for w in words if re.search(r"\d", w["text"]))
        has_lattice = n_lines >= 6 or n_rects >= 3
        has_stream = len(words) >= self.STREAM_MIN_WORDS and digit_lines >= self.STREAM_MIN_DIGIT_LINES
        return has_lattice or has_stream

    def _convert(self, tables, page_no: int, flavor: str) -> List[TableResult]:
        """camelot 结果对象转 TableResult 列表（统一列数、表头判定、合并单元格提取）。"""
        results: List[TableResult] = []
        for t in tables:
            rows = [list(r) for r in t.data]
            if len(rows) < 2:  # 单行/空表丢弃
                continue
            max_cols = max(len(r) for r in rows)
            rows = [list(r) + [""] * (max_cols - len(r)) for r in rows]
            header = self._is_header_row(rows[0])
            results.append(TableResult(
                rows=rows,
                header_row=header,
                header_row_index=0 if header else -1,
                merged_cells=self._extract_merged(t),
                # camelot 1.x 为 bbox、2.x 为 _bbox：getattr 容错
                bbox=self._bbox_to_dict(getattr(t, "bbox", getattr(t, "_bbox", None))),
                flavor=flavor,
                page_no=page_no,
            ))
        return results

    @staticmethod
    def _is_header_row(row: List[str]) -> bool:
        """表头判定：首行非数值单元格占比 > 0.6（设计稿）。"""
        cells = [_clean_cell(c) for c in row if _clean_cell(c)]
        if not cells:
            return False
        numeric = sum(1 for c in cells if _is_numeric(c))
        return (len(cells) - numeric) / len(cells) > 0.6

    @staticmethod
    def _extract_merged(table) -> List[dict]:
        """从 camelot Cell 提取合并单元格元数据（rowspan/colspan）。

        camelot 内部 Cell 结构跨版本有差异，全部用 getattr 容错；
        提取失败仅告警，不影响 Markdown 输出（table.data 已含合并文本）。
        """
        merged: List[dict] = []
        try:
            for cell in table.cells:
                r1 = int(getattr(cell, "r1", getattr(cell, "row", 0)))
                r2 = int(getattr(cell, "r2", getattr(cell, "row", 0)))
                c1 = int(getattr(cell, "c1", getattr(cell, "col", 0)))
                c2 = int(getattr(cell, "c2", getattr(cell, "col", 0)))
                rowspan = r2 - r1 + 1
                colspan = c2 - c1 + 1
                if rowspan > 1 or colspan > 1:
                    merged.append({
                        "row": r1, "col": c1,
                        "rowspan": rowspan, "colspan": colspan,
                        "text": _clean_cell(getattr(cell, "text", "")),
                    })
        except Exception as exc:  # noqa: BLE001
            logger.warning("合并单元格元数据提取失败（不影响 Markdown 输出）: %s", exc)
        return merged

    @staticmethod
    def _bbox_to_dict(bbox) -> dict:
        """camelot bbox（x0, y_top, x1, y_bottom，左上原点）转契约 dict。"""
        if not bbox:
            return {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0}
        x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        return {"x0": min(x0, x1), "y0": min(y0, y1), "x1": max(x0, x1), "y1": max(y0, y1)}
