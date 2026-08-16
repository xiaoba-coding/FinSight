"""财务计算引擎（/calc）：白名单 AST 解释器，确定性执行 NL2Program 程序。

模块职责
--------
- 接收 LLM 生成的受限计算程序（op 白名单）与报表 Markdown 表格，逐步确定性计算；
- 白名单沙箱：仅解释 dict/list/str/int/float/bool 字面量，严禁 eval/exec/动态属性访问；
- 数值全程 Decimal 精确计算（去千分位、括号负值、内联单位）；金额统一归一化到基准单位"元"，
  使跨表（万元/亿元表头）金额可直接比较与运算，同时保留原表单位在步骤文本中展示；
- 单位兼容校验（单位族规则，见 _unit_family / _exec_binary 注释）：add/sub 同族可运算
  （比率族含 倍/次/比率/率/%/常数 互加减、天数族互加减），div 同单位得"倍"，
  比率×金额=金额、金额/金额=倍 等合理组合放开，无法判定安全的组合仍报单位不一致；
  换算须显式 unit_convert（金额族倍率换算、恒等换算、倍↔%）；
- 输出契约（docs/00-索引.md 主控裁决 #2：四端统一 [{step, value, unit}]）：
    * 成功     : {"result": <float>, "unit": "元|%|倍|…", "process_steps": [{"step","value","unit"}, …]}
    * 语义失败 : 200 {"result": null, "unit": null, "process_steps": [], "message": "<原因>"}
    * 结构非法 : 抛 CalcProgramError（路由层映射 400 {"error_code": "INVALID_PROGRAM", …}）

调用方：app/api/routes.py 的 POST /calc（经 run_in_executor 同步执行）。

程序 schema（docs/06-API设计.md §二 + docs/design/05-calc-engine.md）：
    [{"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
     {"op": "div", "a": {"ref": 0}, "b": {"lit": 2}}, …]
- a/b 支持三种形式：{"ref": n}（0 基步骤索引）、{"lit": x}（字面量）、纯数字
  （整数且在 [1, 已执行步数] 内按 1 基步骤索引解释，兼容 API 契约示例，其余按字面量）。
"""
from __future__ import annotations

import io
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import pandas as pd

from app.core.config import get_settings

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# 异常与常量
# ----------------------------------------------------------------------
class CalcProgramError(Exception):
    """程序结构非法（路由层映射 HTTP 400 INVALID_PROGRAM）。

    属性:
        message: 人类可读错误描述
    """

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class CalcSemanticError(Exception):
    """计算语义失败（除零/表不存在/行不存在/单位不一致等，路由层映射 HTTP 200 + result=null）。

    属性:
        message: 人类可读错误描述（前端/Java 透传给用户）
    """

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


# op 白名单（白名单沙箱：不在此集合内的 op 一律 400 INVALID_PROGRAM）
OPS_WHITELIST = frozenset({
    "lookup", "div", "mul", "add", "sub", "compare", "agg", "unit_convert",
})
COMPARE_OPS = frozenset({"gt", "lt", "eq"})
AGG_FUNCS = frozenset({"sum", "avg", "min", "max"})

# 金额单位 → 相对基准单位"元"的倍率（unit_convert 与金额归一化共用）
CURRENCY_UNIT_SCALE: Dict[str, Decimal] = {
    "元": Decimal(1),
    "元人民币": Decimal(1),
    "人民币元": Decimal(1),
    "千元": Decimal(1000),
    "万元": Decimal(10000),
    "万": Decimal(10000),
    "百万元": Decimal(1000000),
    "亿元": Decimal(100000000),
    "亿": Decimal(100000000),
}

# 表名同义词组（设计稿 A3：利润表/合并利润表等；首项为规范名）
TABLE_SYNONYM_GROUPS: List[List[str]] = [
    ["利润表", "合并利润表", "利润及利润分配表"],
    ["资产负债表", "合并资产负债表"],
    ["现金流量表", "合并现金流量表"],
    ["所有者权益变动表", "股东权益变动表", "合并所有者权益变动表"],
]
TABLE_SYNONYM_CANON: Dict[str, str] = {}
for _group in TABLE_SYNONYM_GROUPS:
    for _member in _group:
        TABLE_SYNONYM_CANON[_member] = _group[0]

# 行名同义词组（行名容错匹配；首项为规范名。注意：仅收录语义明确等价的常见称谓，宁缺毋错；
# 全部变体均来自 FinAR-Bench 报表实际行名与 LLM 高频查询的对照，避免臆造歧义映射）：
#   - 账/帐 混用（旧准则报表用"帐"）：应付账款↔应付帐款、应收帐款、预付/预收帐款；
#   - 合计后缀：流动资产/流动负债查询 → 流动资产合计/流动负债合计（报表小计行）；
#   - "固定资产" → 固定资产净额（净额=账面净值，周转率类指标的规范分母；非"固定资产清理"）；
#   - 现金流量表行名常省略"产生的"：经营活动现金流量净额 ↔ 经营活动产生的现金流量净额；
#   - "销售商品、提供劳务收到的现金" vs 报表行名"销售商品提供劳务收到的现金"（无顿号）；
#   - "净资产" = 所有者权益合计（股东权益合计），与 FinAR GT 净资产收益率分母口径一致。
ROW_SYNONYM_GROUPS: List[List[str]] = [
    ["营业总收入", "营业收入"],
    ["归属于母公司股东的净利润", "归属于上市公司股东的净利润",
     "归属于母公司所有者的净利润", "归母净利润"],
    ["所有者权益合计", "净资产", "股东权益合计", "股东权益"],
    ["资产总计", "总资产"],
    ["负债合计", "负债总计", "总负债"],
    ["毛利润", "毛利"],
    ["应付帐款", "应付账款"],
    ["应收帐款", "应收账款"],
    ["预付帐款", "预付账款"],
    ["预收帐款", "预收账款"],
    ["固定资产净额", "固定资产合计", "固定资产"],
    ["流动资产合计", "流动资产"],
    ["流动负债合计", "流动负债"],
    ["经营活动现金流量净额", "经营活动产生的现金流量净额"],
    ["投资活动产生的现金流量净额", "投资活动现金流量净额"],
    ["筹资活动产生的现金流量净额", "筹资活动现金流量净额"],
    ["销售商品提供劳务收到的现金", "销售商品、提供劳务收到的现金"],
]
ROW_SYNONYM_CANON: Dict[str, str] = {}
for _group in ROW_SYNONYM_GROUPS:
    for _member in _group:
        ROW_SYNONYM_CANON[_member] = _group[0]

# 缺失值标记（单元格无有效数值 → 语义失败）
_MISSING_CELL = frozenset({
    "", "-", "—", "－", "--", "—", "n/a", "na", "null", "none", "不适用", "暂无", "无", "未披露",
})


# ----------------------------------------------------------------------
# 文本/数值归一化工具
# ----------------------------------------------------------------------
def _norm_text(s: Any) -> str:
    """去除全部空白（含全角空格），用于表名/期间/单位等归一化比较。"""
    return re.sub(r"\s+", "", str(s))


def _norm_row_name(s: Any) -> str:
    """行名归一化：去空白、去尾部单位括号（如"营业总收入(元)"）、去编号前缀（如"1.营业总收入"）。"""
    s = _norm_text(s)
    s = re.sub(r"[（(](?:元|万元|亿元|千元|百万元|人民币元|元人民币|%|％)[）)]$", "", s)
    s = re.sub(r"^(?:\d+[.、．)）]|[（(]\d+[）)])", "", s)
    return s


def normalize_period(p: Any) -> str:
    """期间归一：'2023年/年度/财年' → '2023'；'YYYY-MM-DD' → 'YYYY'；其余原样（去空白）。"""
    s = _norm_text(p)
    s = re.sub(r"(财年|年度|年)$", "", s)
    m = re.fullmatch(r"(\d{4})[-/.]\d{1,2}[-/.]\d{1,2}", s)
    if m:
        s = m.group(1)
    return s


def _parse_cell(raw: Any) -> Tuple[Optional[Decimal], Optional[str]]:
    """解析单元格原值 → (Decimal 数值, 内联单位 token 或 None)。

    支持：千分位逗号、括号负值（(1,234.5) → -1234.5）、尾部内联单位（万元/亿/%等）、
    缺失标记（"—"/"不适用"等 → (None, None)）。
    """
    s = str(raw).strip()
    low = s.lower()
    if low in _MISSING_CELL:
        return None, None
    # 尾部单位 token（最长优先，避免"万元"被"元"抢先匹配）
    m = re.search(r"(元人民币|亿元|百万元|万元|千元|元|亿|万|%|％)\s*$", s)
    unit: Optional[str] = None
    if m:
        unit = m.group(1)
        s = s[: m.start()].strip()
    # 括号负值（兼容全角括号）
    neg = False
    if (s.startswith("(") and s.endswith(")")) or (s.startswith("（") and s.endswith("）")):
        neg = True
        s = s[1:-1].strip()
    s = s.replace(",", "").replace("，", "").replace(" ", "").replace("－", "-")
    if s in ("", "-", "--"):
        return None, unit  # 分隔符残留等无数字内容
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None, unit
    return (-d if neg else d), unit


def _fmt(d: Decimal) -> str:
    """Decimal → 紧凑展示字符串：最多 8 位小数（去尾零）、整数部分千分位（如 41105000 → '41,105,000'）。"""
    q = d.quantize(Decimal("0.00000001"))
    s = format(q, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    neg = s.startswith("-")
    if neg:
        s = s[1:]
    int_part, _, frac = s.partition(".")
    grouped = re.sub(r"\B(?=(\d{3})+(?!\d))", ",", int_part)
    return ("-" if neg else "") + grouped + ("." + frac if frac else "")


def _to_json_number(d: Decimal) -> float:
    """Decimal → JSON 数值（float；整数型保持 .0 形式，与契约示例 41105000.0 一致）。"""
    return float(d)


# ----------------------------------------------------------------------
# 单位族（unit family）与单位运算规则基础
# ----------------------------------------------------------------------
# 单位族定义（运算兼容性判定基准，宁缺毋错：未知单位仅与自身同单位运算）：
#   money : 金额（元/万元/亿元…；lookup/unit_convert 后运算前由 _normalize_unit 归一化到"元"）
#   pct   : 百分比 %（数值即百分点：25.8% → 25.8，不是 0.258）
#   ratio : 比率/无量纲（"" 常数、倍、次、比率、率、倍数、倍率）
#   days  : 天数（天/日，1天=1日，值尺度相同）
_PCT_UNITS = frozenset({"%", "％"})
_RATIO_UNITS = frozenset({"", "倍", "次", "比率", "率", "倍数", "倍率"})
_DAYS_UNITS = frozenset({"天", "日"})


def _unit_family(unit: str) -> str:
    """单位 → 单位族（money | pct | ratio | days | other）。"""
    if unit in CURRENCY_UNIT_SCALE:
        return "money"
    if unit in _PCT_UNITS:
        return "pct"
    if unit in _DAYS_UNITS:
        return "days"
    if unit in _RATIO_UNITS:
        return "ratio"
    return "other"


def _is_ratio_like(unit: str) -> bool:
    """比率/常数可乘除单位（"" 与 倍/次/比率/率；不含 % 与 天，避免百分比尺度陷阱）。"""
    return unit in _RATIO_UNITS


def _ratio_result_unit(ua: str, ub: str) -> str:
    """比率族运算结果单位优先级：% > 具名比率（倍/次/比率/率） > 常数""。"""
    for u in (ua, ub):
        if u in _PCT_UNITS:
            return u
    for u in (ua, ub):
        if u in _RATIO_UNITS and u != "":
            return u
    return ""


# 表头占位行名（LLM 把表头第一列名当成数据行名的常见错误，仅用于给出明确诊断，不吞错）
_HEADER_PLACEHOLDERS = frozenset({
    "项目", "科目", "项目名称", "指标", "指标名称", "项目/指标", "item", "items",
})

# 包含匹配歧义消解：最高分需至少领先次高分 _ROW_MATCH_GAP 分才采纳（宁缺毋错）
_ROW_MATCH_GAP = 2


def _score_row_candidate(n: str, q: str) -> int:
    """包含匹配候选行名打分（越高越优；分差不足 _ROW_MATCH_GAP 仍判歧义，宁缺毋错）。

    规则（与 find_row 注释对应）：
      * 查询词是行名前缀（流动资产 → 流动资产合计）比中间包含 +120；
      * 更短的行名更优（-len(n)）：流动资产合计 优于 一年内到期的非流动资产；
      * 与查询词同义词组同组 +80（规范名优先的兜底，如 固定资产→固定资产净额）。
    """
    score = 0
    if q in n:
        score += 200
        if n.startswith(q):
            score += 120  # 前缀优先（行名以查询词开头）
    elif n in q:
        score += 200
    if ROW_SYNONYM_CANON.get(n) and ROW_SYNONYM_CANON.get(n) == ROW_SYNONYM_CANON.get(q):
        score += 80
    score -= len(n)  # 更短名优先
    return score


# ----------------------------------------------------------------------
# Markdown 表格代理
# ----------------------------------------------------------------------
_UNIT_LINE_RE = re.compile(
    r"(?:金额单位|单位)\s*[:：]?\s*[（(]?\s*(元人民币|亿元|百万元|万元|千元|元|亿|万|%|％)\s*[）)]?"
)


def _parse_table_unit(md: str) -> str:
    """解析表头单位（如"单位：万元"），未命中兜底"元"（设计稿：单位词典兜底"元"）。"""
    for line in md.splitlines():
        if line.strip().startswith("|"):
            continue  # 表格行内不解析单位
        m = _UNIT_LINE_RE.search(line)
        if m:
            return m.group(1)
    return "元"


def _parse_markdown_table(md: str) -> pd.DataFrame:
    """Markdown 表格 → DataFrame（行名列 + 期间列，单元格为原始字符串）。

    处理：丢弃行首尾管道产生的 "Unnamed" 空列；丢弃 |---| 分隔行；表头去空白。
    异常: CalcSemanticError —— 非 Markdown 表格 / 列数不足 / 无数据行。
    """
    lines = [ln for ln in md.splitlines() if ln.strip().startswith("|")]
    if not lines:
        raise CalcSemanticError("表格内容为空或不是 Markdown 表格")
    try:
        # sep='|' 逐行切分；keep_default_na=False 保留"—"等原始标记便于后续判断
        df = pd.read_csv(io.StringIO("\n".join(lines)), sep="|", dtype=str, keep_default_na=False)
    except Exception as exc:  # noqa: BLE001
        raise CalcSemanticError(f"表格 Markdown 解析失败: {exc}") from exc
    # 丢弃首尾空列（Markdown 行首尾 | 产生的 Unnamed 列）
    df = df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed: ")]
    if df.shape[1] < 2:
        raise CalcSemanticError("表格至少需要 1 列行名 + 1 列数据")
    df.columns = [str(c).strip() for c in df.columns]
    # 丢弃分隔行（| --- | / | :---: | 等，全部单元格为横线）
    sep_mask = df.apply(lambda r: all(re.fullmatch(r":?-{2,}:?", str(v).strip()) for v in r), axis=1)
    df = df[~sep_mask]
    if df.empty:
        raise CalcSemanticError("表格无数据行")
    return df


class CellValue(NamedTuple):
    """lookup/agg 取数结果。

    属性:
        value: 基准单位数值（金额已归一化到"元"）
        unit: 基准单位（"元"|"%"）
        display_token: 展示用单位 token（原表头/内联单位，如"万元"）
        inline: 原值是否内联单位（内联优先于表头单位）
    """

    value: Decimal
    unit: str
    display_token: str
    inline: bool


class MarkdownTable:
    """Markdown 报表表格代理：解析、表单位提取、行名/期间归一匹配、取单元格。

    内部结构（全部键为归一化后文本）：
        _rows:  {归一化行名: 原行名}
        _cols:  {归一化期间: 原列名}
        _cells: {(归一化行名, 归一化期间): 原始单元格字符串}
    """

    def __init__(self, markdown: str, name: str = ""):
        self.name = name
        self.raw = markdown
        self.header_unit = _parse_table_unit(markdown)
        self._rows: Dict[str, str] = {}
        self._cols: Dict[str, str] = {}
        self._cells: Dict[Tuple[str, str], str] = {}
        self._build()

    def _build(self) -> None:
        """由 Markdown 重建内部行/列/单元格索引（表头单位已解析，见 header_unit）。"""
        df = _parse_markdown_table(self.raw)
        label_col = df.columns[0]
        period_cols = list(df.columns[1:])
        # 表头第一列名（如"项目"）：多段合并 markdown（如三大表拼在一个 t1）时，
        # 后续分段的表头行会混入数据区成为假数据行，此处整行无有效数值则跳过（见下）。
        header_label = _norm_row_name(str(df.columns[0]))
        for col in period_cols:
            norm = normalize_period(str(col))
            if norm:
                self._cols.setdefault(norm, str(col).strip())
        for _, row in df.iterrows():
            label = _norm_row_name(str(row[label_col]))
            if not label:
                continue
            if header_label and label == header_label:
                # 与表头同名的行（重复表头）：其单元格是期间字符串而非数值，整行无有效数值才跳过，
                # 避免误删恰好也叫"项目"的真实数据行（真实数据行至少一列可解析为数值）。
                if all(_parse_cell(str(row[c]).strip())[0] is None for c in period_cols):
                    continue
            self._rows.setdefault(label, str(row[label_col]).strip())
            for col in period_cols:
                norm = normalize_period(str(col))
                if norm:
                    self._cells[(label, norm)] = str(row[col]).strip()

    # ---- 行匹配 ----
    def find_row(self, row_q: str) -> str:
        """行名匹配：精确 → 同义词组（组内规范名优先）→ 包含匹配 + 歧义消解评分。

        匹配顺序（宁缺毋错）：
          1) 表头占位名（"项目"/"科目"/"Item" 等）→ 明确诊断错误（LLM 把表头当行名）；
          2) 精确匹配（归一化后行名全等）；
          3) 同义词组：查询词有规范名映射时，取组内行（组首规范名优先，其次更短名）；
          4) 包含匹配（子串/超串）：候选按 _score_row_candidate 打分
             （前缀优先、更短名优先、同义词组同组加分），
             最高分唯一且显著优于次高分（分差 >= _ROW_MATCH_GAP）才采纳，否则仍报歧义。

        参数:
            row_q: 程序中的行名（LLM 生成，可能带编号/单位后缀）
        返回:
            表内原始行名（用于展示与取单元格）
        异常:
            CalcSemanticError: 表头占位名 / 无匹配行 / 匹配到多行（歧义）
        """
        q = _norm_row_name(row_q)
        if not q:
            raise CalcSemanticError(f"行名「{row_q}」无效")
        if q in _HEADER_PLACEHOLDERS:
            raise CalcSemanticError(
                f"行名「{row_q}」是表头占位名（非数据行），请改用具体报表行名（如「营业总收入」「资产总计」）")
        # 1) 精确匹配
        if q in self._rows:
            return self._rows[q]
        # 2) 同义词组：组内规范名（组首项）优先，其次更短名，最后表内顺序
        canon = ROW_SYNONYM_CANON.get(q)
        if canon:
            candidates = [(n, orig) for n, orig in self._rows.items()
                          if ROW_SYNONYM_CANON.get(n) == canon]
            if candidates:
                return min(candidates, key=lambda t: (t[0] != canon, len(t[0])))[1]
        # 3) 包含匹配（子串/超串）+ 歧义消解评分
        hits = [(n, orig) for n, orig in self._rows.items() if q in n or n in q]
        if not hits:
            raise CalcSemanticError(f"表「{self.name}」无行「{row_q}」")
        if len(hits) == 1:
            return hits[0][1]
        scored = sorted(
            ((_score_row_candidate(n, q), n, orig) for n, orig in hits),
            key=lambda t: t[0], reverse=True)
        if scored[0][0] - scored[1][0] >= _ROW_MATCH_GAP:
            return scored[0][2]
        raise CalcSemanticError(
            f"行名「{row_q}」歧义，匹配到多行: {[o for _, _, o in scored]}")

    # ---- 期间匹配 ----
    def resolve_period(self, period: str) -> str:
        """期间归一 + 匹配列；'最近/最新/current/latest' 解析为表内最大年份列。

        参数:
            period: 程序中的期间（如 "2023年"、"2023-12-31"、"最近"）
        返回:
            归一化后的期间列键（_cells 键）
        异常:
            CalcSemanticError: 无该期间列 / 无年份列可解析"最近"
        """
        p = _norm_text(period)
        p = re.sub(r"(财年|年度|年)$", "", p)
        low = p.lower()
        if low in {"最近", "最新", "current", "latest"}:
            year_cols = [c for c in self._cols if re.fullmatch(r"\d{4}", c)]
            if not year_cols:
                raise CalcSemanticError(f"表「{self.name}」无年份列，无法解析期间「{period}」")
            return max(year_cols, key=int)
        if low.startswith("fy"):
            p = p[2:]  # "FY2023" → "2023"
        if p in self._cols:
            return p
        # 兜底：年份 ↔ 完整日期列（"2023" ↔ "2023年12月31日"/"2023-12-31"），命中须唯一（宁缺毋错）
        ym = re.fullmatch(r"(\d{4})", p)
        if ym:
            y = ym.group(1)
            year_hits = [c for c in self._cols if c == y or c.startswith(y + "年")]
            if len(year_hits) == 1:
                return year_hits[0]
        dm = re.fullmatch(r"(\d{4})年\d{1,2}月\d{1,2}日", p)
        if dm and dm.group(1) in self._cols:
            return dm.group(1)
        raise CalcSemanticError(
            f"表「{self.name}」无期间「{period}」列（可用: {sorted(self._cols)[:6]}{'…' if len(self._cols) > 6 else ''}）")

    # ---- 取单元格 ----
    def get_cell(self, row: str, period: str) -> str:
        """按（原始行名, 归一化期间）取原始单元格字符串，缺失返回空串。"""
        return self._cells.get((_norm_row_name(row), period), "")


# ----------------------------------------------------------------------
# 取数 / 单位换算
# ----------------------------------------------------------------------
def _cell_to_base(raw: Any, table: MarkdownTable) -> Optional[CellValue]:
    """单元格原值 → 基准数值与单位（内联单位优先于表头单位；金额归一化到"元"）。

    参数:
        raw: 单元格原始字符串
        table: 所属表格（提供表头单位兜底）
    返回:
        CellValue；无有效数值返回 None
    """
    value, inline_unit = _parse_cell(raw)
    if value is None:
        return None
    unit_token = inline_unit if inline_unit is not None else table.header_unit
    if unit_token in ("%", "％"):
        # 百分比：数值即百分点，单位 %（如 25.8% → 25.8, %）
        return CellValue(value, "%", unit_token, inline_unit is not None)
    if unit_token in CURRENCY_UNIT_SCALE:
        # 金额：按单位倍率归一化到基准"元"（4,110.5万元 → 41105000 元）
        return CellValue(value * CURRENCY_UNIT_SCALE[unit_token], "元", unit_token,
                         inline_unit is not None)
    # 单位词典兜底"元"（设计稿）
    return CellValue(value, "元", unit_token or "元", inline_unit is not None)


def _find_table(name: str, parsed: Dict[str, MarkdownTable]) -> MarkdownTable:
    """表名归一匹配：精确 → 同义词 → 前缀唯一匹配（设计稿 A3）；失败/歧义抛 CalcSemanticError。

    参数:
        name: 程序中的表名（LLM 生成）
        parsed: 已解析表格（键为请求 tables 的原始键）
    返回:
        匹配的 MarkdownTable
    异常:
        CalcSemanticError: 表不存在 / 表名歧义（多候选）
    """
    n = _norm_text(name)
    if not n:
        raise CalcSemanticError(f"表名「{name}」无效")
    norm_to_key = {_norm_text(k): k for k in parsed}
    # 1) 精确匹配
    if n in norm_to_key:
        return parsed[norm_to_key[n]]
    # 2) 同义词（利润表 ↔ 合并利润表 等）
    canon = TABLE_SYNONYM_CANON.get(n)
    if canon:
        for k in parsed:
            if TABLE_SYNONYM_CANON.get(_norm_text(k)) == canon:
                return parsed[k]
    # 3) 前缀唯一匹配（"利润" → "利润表"）；多候选 → 歧义失败
    hits = [k for k in parsed if _norm_text(k).startswith(n) or n.startswith(_norm_text(k))]
    if len(hits) == 1:
        return parsed[hits[0]]
    if len(hits) > 1:
        raise CalcSemanticError(f"表名「{name}」歧义，匹配到多张表: {hits}")
    raise CalcSemanticError(f"表不存在: {name}（可用表: {list(parsed)}）")


# ----------------------------------------------------------------------
# 操作数解析（ref/lit/纯数字）
# ----------------------------------------------------------------------
def _ref_value(ref: int, i: int, steps: List[dict]) -> Tuple[Decimal, str, str]:
    """取前面已执行步骤的值 (value, unit, name)。ref 越界属结构错误 → CalcProgramError。

    参数:
        ref: 0 基步骤索引（须 < 当前已执行步数，设计稿：ref < 当前索引）
        i: 当前步骤序号（用于报错定位）
        steps: 已执行步骤结果列表
    返回:
        (value, unit, name)；name 用于后续步骤文本展示
    异常:
        CalcProgramError: ref 越界（结构非法，400）
    """
    if ref < 0 or ref >= len(steps):
        raise CalcProgramError(
            f"第{i + 1}步引用步骤 {ref} 越界（当前已执行 {len(steps)} 步，0 基索引）")
    s = steps[ref]
    return s["value"], s["unit"], s["name"]


def _resolve_operand(val: Any, i: int, steps: List[dict]) -> Tuple[Decimal, str, str]:
    """解析 a/b 操作数 → (value, unit, name)。

    支持（docs/06-API设计.md §二 + design/05 §2）：
        {"ref": n}   —— 0 基步骤索引；
        {"lit": x}   —— 字面量数字（无量纲）；
        纯数字        —— 整数且在 [1, 已执行步数] 内按 1 基步骤索引解释（API 契约兼容），
                         否则按字面量处理。
    异常:
        CalcProgramError: 操作数类型非法（结构错误，400）
    """
    if isinstance(val, dict):
        if "ref" in val:
            ref = val["ref"]
            if isinstance(ref, bool) or not isinstance(ref, int):
                raise CalcProgramError(f"第{i + 1}步操作数 ref 必须是整数")
            return _ref_value(ref, i, steps)
        if "lit" in val:
            lit = val["lit"]
            if isinstance(lit, bool) or not isinstance(lit, (int, float)):
                raise CalcProgramError(f"第{i + 1}步操作数 lit 必须是数字")
            return Decimal(str(lit)), "", "常数"
        raise CalcProgramError(f"第{i + 1}步操作数对象必须含 ref 或 lit 键")
    if isinstance(val, bool):
        raise CalcProgramError(f"第{i + 1}步操作数类型非法（不允许布尔值）")
    if isinstance(val, (int, float)):
        # 纯整数且落在已执行步骤范围内 → 1 基步骤索引（API 契约示例 div a=2 b=1）
        if isinstance(val, int) and 1 <= val <= len(steps):
            return _ref_value(val - 1, i, steps)
        return Decimal(str(val)), "", "常数"
    raise CalcProgramError(f"第{i + 1}步操作数类型非法: {type(val).__name__}")


def _normalize_unit(operand: Tuple[Decimal, str, str]) -> Tuple[Decimal, str, str]:
    """金额单位（万元/亿元等）归一化到基准"元"，使同基准单位可直接比较与运算。"""
    value, unit, name = operand
    scale = CURRENCY_UNIT_SCALE.get(unit)
    if scale is not None:
        return value * scale, "元", name
    return operand


# ----------------------------------------------------------------------
# 各 op 执行
# ----------------------------------------------------------------------
def _exec_lookup(step: dict, i: int, parsed: Dict[str, MarkdownTable]) -> dict:
    """lookup：取单元格值，(value, unit) 随步传播；表单位解析并归一化到基准单位。

    返回:
        {"value", "unit", "name", "text"}；text 形如"营业总收入 = 4,110.5万元"
    异常:
        CalcSemanticError: 表/行/期间不存在、数值缺失
    """
    table = _find_table(step["table"], parsed)
    row = table.find_row(step["row"])
    col = table.resolve_period(step["period"])
    raw = table.get_cell(row, col)
    cell = _cell_to_base(raw, table)
    if cell is None:
        # 可诊断性提示：原值形如期间字符串（如 '2023年12月31日'）说明命中的是重复表头/期间行
        hint = ""
        if re.fullmatch(r"\d{4}年\d{1,2}月\d{1,2}日", str(raw).strip()) or \
                re.fullmatch(r"\d{4}", str(raw).strip()):
            hint = "（单元格疑似表头/期间行，行名可能取错）"
        raise CalcSemanticError(
            f"行「{row}」在期间「{step['period']}」无有效数值（原值 {raw!r}）{hint}")
    # 步骤文本：展示原表单位下的数值（内联单位原样展示；否则原值 + 表头/兜底单位），
    # 与契约示例一致（"营业总收入 = 4,110.5万元"；value 字段为归一化后的 41105000.0 元）
    raw_str = str(raw).strip()
    token = cell.display_token
    if cell.inline:
        display = raw_str
    elif token:
        display = raw_str + ("" if raw_str.endswith(token) else token)
    else:
        display = raw_str
    text = f"{row} = {display}"
    return {"value": cell.value, "unit": cell.unit, "name": row, "text": text}


def _exec_binary(op: str, step: dict, i: int, steps: List[dict]) -> dict:
    """div/mul/add/sub：二元运算 + 单位兼容校验（单位族规则，见 _unit_family/_exec_binary 注释）。"""
    va, ua, na = _normalize_unit(_resolve_operand(step["a"], i, steps))
    vb, ub, nb = _normalize_unit(_resolve_operand(step["b"], i, steps))
    sym = {"add": "+", "sub": "-", "mul": "×", "div": "/"}[op]
    # 可选 label 字段：LLM 可为步骤命名（如"毛利率"），用于步骤文本展示
    name = step.get("label") or f"{na} {sym} {nb}"
    if op in ("add", "sub"):
        # ---- add/sub 单位兼容规则（宁缺毋错）----
        #   同单位直接加减（元+元=元、%+%=%、天+天=天、未知同单位=自身）；
        #   比率族（""常数/倍/次/比率/率/%）内可互加减：结果 % > 具名比率 > ""，
        #     覆盖 LLM 高频组合 "倍-常数"（增长率=本期/上期-1）、"常数-倍" 等；
        #   天数族（天/日）互加减（1天=1日，值尺度相同）；
        #   金额（元）仅与金额加减；金额±比率/天数/常数、天数±比率 拒绝。
        fa, fb = _unit_family(ua), _unit_family(ub)
        if ua == ub:
            value = va + vb if op == "add" else va - vb
            unit = ua
        elif fa == "money" or fb == "money":
            raise CalcSemanticError(
                f"单位不一致：{na}（{ua}）与 {nb}（{ub}）不能{'相加' if op == 'add' else '相减'}")
        elif fa == "days" or fb == "days":
            raise CalcSemanticError(
                f"单位不一致：天数（{ua}/{ub}）只能与天数{'相加' if op == 'add' else '相减'}"
                f"（{na} 与 {nb}）")
        elif fa in ("pct", "ratio") and fb in ("pct", "ratio"):
            value = va + vb if op == "add" else va - vb
            unit = _ratio_result_unit(ua, ub)
        else:
            raise CalcSemanticError(
                f"单位不一致：{na}（{ua}）与 {nb}（{ub}）不能{'相加' if op == 'add' else '相减'}")
    elif op == "mul":
        # ---- mul 单位兼容规则（宁缺毋错）----
        #   比率/常数(不含%) × 金额 = 金额；金额 × 比率/常数 = 金额（倍×元=元）；
        #   比率族(含%但不同时为两个%)内部：结果 % > 具名比率 > ""（%×% 尺度陷阱拒绝）；
        #   天数 × 比率/常数 = 天数；天数 × 天数/金额/% 拒绝；金额×金额 拒绝。
        fa, fb = _unit_family(ua), _unit_family(ub)
        ra, rb = _is_ratio_like(ua), _is_ratio_like(ub)
        if fa == "money" and rb:
            value, unit = va * vb, ua          # 元×倍=元、元×常数=元
        elif ra and fb == "money":
            value, unit = va * vb, ub          # 倍×元=元、常数×元=元
        elif fa in ("pct", "ratio") and fb in ("pct", "ratio") and not (fa == "pct" and fb == "pct"):
            value, unit = va * vb, _ratio_result_unit(ua, ub)  # 倍×常数=""/倍、%×常数=%、倍×%=%
        elif (fa == "days" and rb) or (ra and fb == "days"):
            value, unit = va * vb, (ua if fa == "days" else ub)  # 天×常数=天、常数×天=天
        else:
            raise CalcSemanticError(
                f"单位不一致：乘法要求至少一侧无量纲（{na}={ua}，{nb}={ub}）")
    else:  # div
        # ---- div 单位兼容规则（宁缺毋错）----
        #   金额/金额=倍、天数/天数=倍、%/%=倍（同单位量纲相消得比值）；
        #   金额/比率(或常数)=金额（如 营业总收入/周转率、营业收入/1000）；
        #   比率/金额=拒绝（1/元 无意义，修正旧实现静默产出错误单位"元"）；
        #   比率/比率：常数/比率=比率（倒数，如 1/周转率）、其余=无量纲；
        #   %/比率(或常数)=%（如 25.8%/2）、比率/%、天数/比率(或常数)=天数；
        #   金额/%、天数/金额、金额/天数、%/金额、天数/% 等其余组合拒绝。
        if vb == 0:
            raise CalcSemanticError(f"除零错误：第{i + 1}步 {na} / {nb}，除数为 0")
        fa, fb = _unit_family(ua), _unit_family(ub)
        ra, rb = _is_ratio_like(ua), _is_ratio_like(ub)
        if fa == "money" and fb == "money":
            value, unit = va / vb, "倍"
        elif fa == "money" and rb:
            value, unit = va / vb, ua          # 金额/比率=金额、金额/常数=金额
        elif ra and fb == "money":
            raise CalcSemanticError(f"单位不一致：{na}（{ua}）除以 {nb}（{ub}）无意义（比率/金额）")
        elif fa == "pct" and fb == "pct":
            value, unit = va / vb, "倍"
        elif fa == "pct" and rb:
            value, unit = va / vb, ua          # %/常数=%、%/比率=%
        elif ra and fb == "pct":
            raise CalcSemanticError(f"单位不一致：{na}（{ua}）除以 {nb}（{ub}）无意义（比率/百分比）")
        elif fa == "days" and fb == "days":
            value, unit = va / vb, "倍"
        elif fa == "days" and rb:
            value, unit = va / vb, ua          # 天数/常数=天数
        elif ra and fb == "days":
            raise CalcSemanticError(f"单位不一致：{na}（{ua}）除以 {nb}（{ub}）无意义（比率/天数）")
        elif ua == ub:
            value, unit = va / vb, "倍"         # 未知同单位兜底（与既有行为一致）
        else:
            raise CalcSemanticError(f"单位不一致：{na}（{ua}）与 {nb}（{ub}）不能相除")
    text = f"{name} = {_fmt(value)}{unit}"
    return {"value": value, "unit": unit, "name": name, "text": text}


def _exec_compare(step: dict, i: int, steps: List[dict]) -> dict:
    """compare：gt/lt/eq 比较，返回布尔（值为 1/0，单位空）。"""
    va, ua, na = _normalize_unit(_resolve_operand(step["a"], i, steps))
    vb, ub, nb = _normalize_unit(_resolve_operand(step["b"], i, steps))
    cmp_op = step["cmp"]
    if ua != ub:
        raise CalcSemanticError(f"单位不一致：{na}（{ua}）与 {nb}（{ub}）不可比较")
    if cmp_op == "gt":
        ok, sym = va > vb, ">"
    elif cmp_op == "lt":
        ok, sym = va < vb, "<"
    else:
        ok, sym = va == vb, "=="
    name = f"{na} {sym} {nb}"
    text = f"{name} = {'成立' if ok else '不成立'}"
    return {"value": Decimal(1) if ok else Decimal(0), "unit": "", "name": name, "text": text}


def _exec_agg(step: dict, i: int, parsed: Dict[str, MarkdownTable]) -> dict:
    """agg：同一行跨期聚合（sum/avg/min/max），各期单位须一致。"""
    table = _find_table(step["table"], parsed)
    row = table.find_row(step["row"])
    func = step["func"]
    values: List[Decimal] = []
    units: List[str] = []
    for p in step["periods"]:
        col = table.resolve_period(p)
        raw = table.get_cell(row, col)
        cell = _cell_to_base(raw, table)
        if cell is None:
            raise CalcSemanticError(f"行「{row}」在期间「{p}」无有效数值（原值 {raw!r}）")
        values.append(cell.value)
        units.append(cell.unit)
    if len(set(units)) != 1:
        raise CalcSemanticError(f"单位不一致：聚合期间单位不同 {sorted(set(units))}")
    unit = units[0]
    if func == "sum":
        value = sum(values, Decimal(0))
    elif func == "avg":
        value = sum(values, Decimal(0)) / Decimal(len(values))
    elif func == "min":
        value = min(values)
    else:  # max
        value = max(values)
    name = f"{func}({row})"
    text = f"{name}（{','.join(step['periods'])}） = {_fmt(value)}{unit}"
    return {"value": value, "unit": unit, "name": name, "text": text}


def _exec_unit_convert(step: dict, i: int, steps: List[dict]) -> dict:
    """unit_convert：显式单位换算（金额族；百分比/比率/天数族的恒等与 倍↔% 换算）。

    语义：操作数按自身单位折算基准值，再按目标单位 to 输出；
    from 参数校验同族（金额↔金额），操作数为字面量时按 from 解释。
    兼容规则（宁缺毋错）：
      * from == to：任意单位恒等换算（值不变），修复 LLM 生成 from=天,to=天 / 倍→倍 等失败；
      * 金额族：按倍率换算（既有行为）；
      * 倍→%（×100）、%→倍（÷100）：比率单位换算（0.5 倍 = 50%），修复「单位「倍」不支持换算」；
      * 其余组合仍拒绝。
    """
    value, unit, name = _resolve_operand(step["a"], i, steps)
    frm = _norm_text(step["from"])
    to = _norm_text(step["to"])
    if frm == to:
        # 恒等换算：任意单位 from→同单位（含 天→天、倍→倍、常数→常数）
        new_value, new_unit = value, to
    elif unit in CURRENCY_UNIT_SCALE:
        # 金额：先按自身单位折算基准"元"，再换算到 to（支持 to=万元/亿元 等展示单位）
        if frm not in CURRENCY_UNIT_SCALE:
            raise CalcSemanticError(f"单位换算失败：from={frm} 不是金额单位")
        if to not in CURRENCY_UNIT_SCALE:
            raise CalcSemanticError(f"单位换算失败：不能将金额换算为 {to}")
        base = value * CURRENCY_UNIT_SCALE[unit]
        new_value = base / CURRENCY_UNIT_SCALE[to]
        new_unit = to
    elif unit in _PCT_UNITS:
        # 百分比操作数：%→% 恒等；%→倍 除以 100（25.8% = 0.258 倍）
        if to in _PCT_UNITS and frm in ("", "%", "％"):
            new_value, new_unit = value, "%"
        elif to == "倍" and frm in ("", "%", "％"):
            new_value, new_unit = value / Decimal(100), "倍"
        else:
            raise CalcSemanticError(f"单位换算失败：百分比只能换算为百分比或倍（from={frm}, to={to}）")
    elif unit == "":
        # 字面量：按 from 单位解释后换算到 to
        if frm in CURRENCY_UNIT_SCALE and to in CURRENCY_UNIT_SCALE:
            new_value = value * CURRENCY_UNIT_SCALE[frm] / CURRENCY_UNIT_SCALE[to]
            new_unit = to
        elif frm == "倍" and to in _PCT_UNITS:
            new_value, new_unit = value * Decimal(100), "%"
        elif frm in _PCT_UNITS and to == "倍":
            new_value, new_unit = value / Decimal(100), "倍"
        else:
            raise CalcSemanticError(f"单位换算失败：字面量需在金额单位间换算（from={frm}, to={to}）")
    else:
        # 带单位操作数（倍/次/天数等）：仅支持 倍↔% 或恒等（恒等已在上方处理）
        if unit in _RATIO_UNITS and unit != "" and to in _PCT_UNITS:
            new_value, new_unit = value * Decimal(100), "%"
        elif unit in _PCT_UNITS and to == "倍":
            new_value, new_unit = value / Decimal(100), "倍"
        else:
            raise CalcSemanticError(f"单位换算失败：单位「{unit}」不支持换算")
    text = f"{name} 由 {frm} 换算为 {to} = {_fmt(new_value)}{new_unit}"
    return {"value": new_value, "unit": new_unit, "name": f"{name}→{to}", "text": text}


def _exec_step(op: str, step: dict, i: int, steps: List[dict],
               parsed: Dict[str, MarkdownTable]) -> dict:
    """op 分发执行（validate_program 已保证 op 在白名单内）。"""
    if op == "lookup":
        return _exec_lookup(step, i, parsed)
    if op in ("add", "sub", "mul", "div"):
        return _exec_binary(op, step, i, steps)
    if op == "compare":
        return _exec_compare(step, i, steps)
    if op == "agg":
        return _exec_agg(step, i, parsed)
    if op == "unit_convert":
        return _exec_unit_convert(step, i, steps)
    raise CalcProgramError(f"op 不在白名单: {op!r}")


# ----------------------------------------------------------------------
# 程序校验（结构错误 → CalcProgramError → 400）
# ----------------------------------------------------------------------
def _validate_operand(val: Any, i: int) -> None:
    """校验操作数结构（ref/lit 类型、禁止布尔、对象须含其一）。"""
    if isinstance(val, dict):
        if "ref" in val and "lit" in val:
            raise CalcProgramError(f"第{i + 1}步操作数不能同时含 ref 与 lit")
        if "ref" in val:
            ref = val["ref"]
            if isinstance(ref, bool) or not isinstance(ref, int):
                raise CalcProgramError(f"第{i + 1}步操作数 ref 必须是整数")
        elif "lit" in val:
            lit = val["lit"]
            if isinstance(lit, bool) or not isinstance(lit, (int, float)):
                raise CalcProgramError(f"第{i + 1}步操作数 lit 必须是数字")
        else:
            raise CalcProgramError(f"第{i + 1}步操作数对象必须含 ref 或 lit 键")
    elif isinstance(val, bool) or not isinstance(val, (int, float)):
        raise CalcProgramError(f"第{i + 1}步操作数类型非法: {type(val).__name__}")


def validate_program(program: Any, max_steps: int) -> None:
    """程序结构预检：数组/非空/步数上限/op 白名单/各 op 必备参数/操作数类型。

    参数:
        program: LLM 生成的程序（应为基础类型构成的 JSON 数组）
        max_steps: 步数上限（防恶意超长程序）
    异常:
        CalcProgramError: 任一结构问题（路由层映射 400 INVALID_PROGRAM）
    """
    if not isinstance(program, list):
        raise CalcProgramError("program 必须是数组")
    if not program:
        raise CalcProgramError("program 不能为空数组")
    if len(program) > max_steps:
        raise CalcProgramError(f"program 步数超过上限 {max_steps}")
    for i, st in enumerate(program):
        if not isinstance(st, dict):
            raise CalcProgramError(f"第{i + 1}步必须是 JSON 对象")
        op = st.get("op")
        if not isinstance(op, str) or op not in OPS_WHITELIST:
            raise CalcProgramError(
                f"第{i + 1}步 op 非法或不在白名单: {op!r}（白名单: {sorted(OPS_WHITELIST)}）")
        if op == "lookup":
            for key in ("table", "row", "period"):
                v = st.get(key)
                if not isinstance(v, str) or not v.strip():
                    raise CalcProgramError(f"第{i + 1}步 lookup 缺少非空字符串参数 {key}")
        elif op in ("add", "sub", "mul", "div"):
            for key in ("a", "b"):
                if key not in st:
                    raise CalcProgramError(f"第{i + 1}步 {op} 缺少参数 {key}")
                _validate_operand(st[key], i)
        elif op == "compare":
            for key in ("a", "b"):
                if key not in st:
                    raise CalcProgramError(f"第{i + 1}步 compare 缺少参数 {key}")
                _validate_operand(st[key], i)
            cmp_op = st.get("cmp")
            if cmp_op not in COMPARE_OPS:
                raise CalcProgramError(f"第{i + 1}步 compare 的 cmp 必须为 gt/lt/eq，实际: {cmp_op!r}")
        elif op == "agg":
            for key in ("table", "row"):
                v = st.get(key)
                if not isinstance(v, str) or not v.strip():
                    raise CalcProgramError(f"第{i + 1}步 agg 缺少非空字符串参数 {key}")
            periods = st.get("periods")
            if not isinstance(periods, list) or not periods:
                raise CalcProgramError(f"第{i + 1}步 agg 的 periods 必须是非空数组")
            for p in periods:
                if not isinstance(p, str) or not p.strip():
                    raise CalcProgramError(f"第{i + 1}步 agg 的 periods 每项必须是非空字符串")
            func = st.get("func")
            if func not in AGG_FUNCS:
                raise CalcProgramError(f"第{i + 1}步 agg 的 func 必须为 sum/avg/min/max，实际: {func!r}")
        elif op == "unit_convert":
            if "a" not in st:
                raise CalcProgramError(f"第{i + 1}步 unit_convert 缺少参数 a")
            _validate_operand(st["a"], i)
            for key in ("from", "to"):
                v = st.get(key)
                if not isinstance(v, str) or not v.strip():
                    raise CalcProgramError(f"第{i + 1}步 unit_convert 缺少非空字符串参数 {key}")


def validate_tables(tables: Any) -> Dict[str, str]:
    """校验 tables 参数：须为 {表名: Markdown字符串} 映射（允许省略 → 空映射）。"""
    if tables is None:
        return {}
    if not isinstance(tables, dict):
        raise CalcProgramError("tables 必须是对象（表名 → Markdown 字符串）")
    for k, v in tables.items():
        if not isinstance(v, str):
            raise CalcProgramError(f"表「{k}」内容必须是字符串（Markdown 表格）")
    return tables


# ----------------------------------------------------------------------
# 对外入口
# ----------------------------------------------------------------------
def calculate(program: Any, tables: Any) -> dict:
    """执行计算程序，返回契约响应。

    参数:
        program: NL2Program 程序数组（op 白名单见 OPS_WHITELIST）
        tables: {表名: Markdown 表格字符串}
    返回:
        成功: {"result", "unit", "process_steps": [{"step","value","unit"}, …]}
        语义失败: {"result": null, "unit": null, "process_steps": [], "message": "<原因>"}
    异常:
        CalcProgramError: 程序结构非法（路由层映射 400 INVALID_PROGRAM）
    """
    settings = get_settings()
    validate_program(program, settings.calc_max_steps)
    tables = validate_tables(tables)
    # 表格预处理：统一解析为 MarkdownTable（表名归一/行名索引/期间索引构建一次）
    parsed: Dict[str, MarkdownTable] = {k: MarkdownTable(v, name=k) for k, v in tables.items()}
    steps: List[dict] = []
    for i, step in enumerate(program):
        op = step["op"]
        try:
            res = _exec_step(op, step, i, steps, parsed)
        except CalcSemanticError as exc:
            # 语义失败：契约要求 200 + result=null + 空 steps + 原因（不抛 500）
            logger.info("计算语义失败（第%d步 %s）: %s", i + 1, op, exc.message)
            return {"result": None, "unit": None, "process_steps": [], "message": exc.message}
        steps.append(res)
    last = steps[-1]
    # 契约（主控裁决 #2）：process_steps 每项含 unit 字段；顶层 unit 兜底
    return {
        "result": _to_json_number(last["value"]),
        "unit": last["unit"],
        "process_steps": [
            {"step": s["text"], "value": _to_json_number(s["value"]), "unit": s["unit"]}
            for s in steps
        ],
    }
