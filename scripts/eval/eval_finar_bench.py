# -*- coding: utf-8 -*-
"""FinAR-Bench 完整评测（eval_finar_bench.py）

覆盖 dev.txt 全部三类任务（10 家 / 130 条）：
- fact（60）：检索提取命中 → 复用 eval_retrieval（见 retrieval 报告）
- indicator（60）：NL2Program（DeepSeek）→ calc 引擎确定性计算指标值 → 数值 EM/相对误差
- reasoning（10）：条件模板解析 → calc 引擎确定性计算 → 0/1 判断 → 精确率

表格输入：dev.txt 的 table 字段（GT 标准报表）——隔离"计算/推理能力"评测，
检索质量单独由 eval_retrieval 评测（全量语料 R@5/10/20）。
计算全程走 calc 引擎（AST 白名单 + Decimal），不依赖 LLM 做数值运算。

2026-08 优化（对应 finar-test-20260816-001954 失败报告）：
1. indicator 拆条生成：一次 N 指标长程序 → 每指标独立 NL2Program（短程序），
   规避 max_tokens 截断（llm_error:Unterminated string）与多指标步骤对齐失败，
   单指标失败只影响该指标（per_metric status），size=16/32 任务 n_pred 恢复；
   指标级并发复用任务线程池（扁平化 unit）。
2. 条件解析器通用化：parse_condition 输出统一结构
   {kind, metric_a, metric_b, op, target, up}，支持趋势/阈值/比较/比率四大类
   中文句式（验证集 = FinAR dev/test 64 条官方条件，论文 Table 8）。
3. 公式库口径对齐 FinAR-Bench 论文 Table 7（docs/eval/research/finar_bench_arxiv_html.txt）：
   周转天数 360（原 365）、速动比率 4 项减项、期间费用率=毛利率-净利率、
   应付账款周转率官方公式、ROE/ROA/周转率平均余额口径、新增流动/固定资产周转率。
4. llm_nl2program max_tokens 1500 → 4000。
5. keep 输出增强：per_metric status（ok/schema/calc_semantic/llm_error/no_steps），
   summary 增加 per_metric_status 与按失败类型的指标级统计 per_fail_metrics。

评测算法（任务 EM、item P/R、reasoning P/R）口径保持不变。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (get_deepseek_config, get_parse_client, load_config, out_path,
                    timestamp_str, write_json_report, md_table_to_rows)
from rms_eval import aggregate_pr, rms_pr

FINAR_DEV = Path(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\dev.txt")
FINAR_TEST = Path(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\test.txt")

# ---- calc 引擎契约（与 eval_e2e 一致）----
OPS_WHITELIST = frozenset({"lookup", "div", "mul", "add", "sub", "compare", "agg", "unit_convert"})
AGG_FUNCS = frozenset({"sum", "avg", "min", "max"})
COMPARE_OPS = frozenset({"gt", "lt", "eq"})

# 单指标 LLM 生成上限（deepseek-chat 支持 8K 输出；单指标程序 10~30 步 JSON 足够）
LLM_MAX_TOKENS = 4000


def load_finar(path: Path) -> List[Dict[str, Any]]:
    """加载 FinAR-Bench txt（每行一家公司）。"""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            out.append(d)
    return out


def table_to_calc_input(table_md: str) -> Dict[str, Any]:
    """FinAR-Bench 报表 markdown → calc 输入描述（列/行/实体）。"""
    rows = md_table_to_rows(table_md)
    if not rows:
        return {"columns": [], "row_names": [], "table_md": ""}
    header = [c for c in rows[0] if c and c.strip()]
    row_names = [r[0].strip() for r in rows[1:] if r and r[0].strip()]
    return {"columns": header, "row_names": row_names, "table_md": table_md}


# ---------------------------------------------------------------------------
# NL2Program（复用 eval_e2e 提示与调用）
# ---------------------------------------------------------------------------
from eval_e2e import SYSTEM_PROMPT, extract_program_json, validate_program_client  # noqa: E402


def _norm_metric(s: str) -> str:
    """指标/条件文本归一化：去空白、去括号、帐→账（FinAR 行名混用「帐/账」）。"""
    return re.sub(r"[\s，,、（）()%]", "", str(s)).replace("帐", "账")


def build_user_prompt_finar(task: str, table_info: Dict[str, Any], metrics: List[str]) -> str:
    """indicator 任务用户提示（多指标版，保留供参考/回归）：任务 + 表格 + 期望指标。"""
    cols = " | ".join(table_info["columns"])
    rows = ", ".join(table_info["row_names"][:40])
    return (f"问题：{task}\n\n可用表格：\n- 表名: t1\n- 列: {cols}\n- 实体（第一列取值）: {rows}\n"
            f"需要计算的指标（按此顺序，程序的最后 {len(metrics)} 步分别对应这 {len(metrics)} 个指标，"
            f"且每步必须带 label 字段标注指标名，如 {{\"op\":\"div\",...,\"label\":\"销售毛利率\"}}）："
            f"{', '.join(metrics)}\n\n请生成计算程序（JSON 数组）：")


# ---- 官方指标公式（FinAR-Bench 论文 Table 7，docs/eval/research/finar_bench_arxiv_html.txt）----
# 键为 _norm_metric 归一化后的指标名；"平均"= 本期与上期期末余额的平均值。
_FORMULA_HINTS = {
    "资产负债率": "负债总额/资产总额",
    "速动比率": "(流动资产-存货-预付账款-一年内到期的非流动资产-其他流动资产)/流动负债",
    "流动比率": "流动资产/流动负债",
    "权益乘数": "资产总额/股东权益合计",
    "销售毛利率": "(营业收入-营业成本)/营业收入",
    "毛利率": "(营业收入-营业成本)/营业收入",
    "销售净利率": "净利润/营业收入",
    "净利率": "净利润/营业收入",
    "营业净利率": "净利润/营业收入",
    "总资产收益率": "净利润/平均总资产",
    "总资产报酬率": "净利润/平均总资产",
    "净资产收益率": "归属于母公司所有者的净利润/平均归属于母公司所有者权益",
    "权益净利率": "归属于母公司所有者的净利润/平均归属于母公司所有者权益",
    "总资产周转率": "营业收入/平均总资产",
    "资产周转率": "营业收入/平均总资产",
    "流动资产周转率": "营业收入/平均流动资产",
    "固定资产周转率": "营业收入/平均固定资产净额",
    "应收账款周转率": "营业收入/平均应收账款",
    "应收账款周转次数": "营业收入/平均应收账款",
    "应收账款周转天数": "360/应收账款周转率",
    "存货周转率": "营业成本/平均存货",
    "存货周转次数": "营业成本/平均存货",
    "存货周转天数": "360/存货周转率",
    "应付账款周转率": "(期末存货+营业成本-期初存货)/平均应付账款",
    "应付账款周转次数": "(期末存货+营业成本-期初存货)/平均应付账款",
    "应付账款周转天数": "360/应付账款周转率",
    "营业周期": "存货周转天数+应收账款周转天数",
    "产权比率": "负债总额/归属于母公司所有者权益",
    "期间费用率": "销售毛利率-销售净利率",
    "经营活动现金流量净额与净利润的比例": "经营活动现金流量净额/净利润",
    "销售商品提供劳务收到的现金与营业收入的比例": "销售商品提供劳务收到的现金/营业收入",
}

_AVG_NOTE = "；注意「平均」= 本期与上期期末余额的平均值（表格列出的两个期间各取一次再求平均）"


def build_user_prompt_finar_single(task: str, table_info: Dict[str, Any], metric: str) -> str:
    """indicator 拆条：单指标用户提示（官方公式 hint，few-shot 更准、程序更短）。"""
    cols = " | ".join(table_info["columns"])
    rows = ", ".join(table_info["row_names"][:60])
    hint = _FORMULA_HINTS.get(_norm_metric(metric))
    h = ""
    if hint:
        h = (f"\n该指标「{metric}」的官方计算公式：{hint}"
             + (_AVG_NOTE if "平均" in hint else "") + "\n")
    return (f"问题：{task}\n（本任务只需计算指标【{metric}】这一个指标，忽略其他指标）\n\n"
            f"可用表格：\n- 表名: t1\n- 列: {cols}\n- 实体（第一列取值）: {rows}\n{h}"
            f"请生成该指标的计算程序（JSON 数组）：程序最后一个步骤即为【{metric}】的值，"
            f"并给最后一步加 label 字段标注该指标名。")


def llm_nl2program(user_prompt: str, ds_cfg: Dict[str, str], max_tokens: int, temperature: float,
                   retries: int = 3) -> Tuple[Any, str]:
    """调 DeepSeek 生成程序（带指数退避重试）。返回 (program, err)。"""
    last_err = ""
    for attempt in range(retries):
        try:
            resp = __import__("httpx").post(
                ds_cfg["url"] + "/chat/completions",
                headers={"Authorization": f"Bearer {ds_cfg['key']}"},
                json={"model": ds_cfg["model"],
                      "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                   {"role": "user", "content": user_prompt}],
                      "temperature": temperature, "max_tokens": max_tokens},
                timeout=120)
            if resp.status_code != 200:
                last_err = f"llm_http_{resp.status_code}"
            else:
                text = resp.json()["choices"][0]["message"]["content"]
                return extract_program_json(text), ""
        except Exception as exc:  # noqa: BLE001
            last_err = f"llm_error:{str(exc)[:60]}"
        if attempt < retries - 1:
            import time
            time.sleep(2 * (attempt + 1))
    return None, last_err


def run_calc(client, program: Any, table_md: str) -> Tuple[Optional[List[Any]], str]:
    """调 8801 /calc。返回 (steps, status)。"""
    try:
        resp = client.post("/calc", json={"program": program, "tables": {"t1": table_md}}, timeout=60)
        if resp.status_code == 200:
            data = resp.json()
            steps = data.get("steps") or data.get("process_steps") or []
            if data.get("message") and not steps:
                return [], f"calc_semantic:{str(data.get('message'))[:60]}"
            return steps, "success"
        return None, f"calc_http_{resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        return None, f"calc_http_error:{str(exc)[:50]}"


def normalize_num(v: Any) -> Optional[float]:
    """步骤结果 → float；dict 取 value 字段。"""
    if isinstance(v, dict):
        v = v.get("value", v)
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", "").replace("%", "").strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


def gt_metrics(ground_truth: str) -> List[Tuple[str, float]]:
    """解析 indicator GT 表：[(指标名, 数值)]。"""
    out = []
    for r in md_table_to_rows(ground_truth)[1:]:
        if not r or not r[0].strip():
            continue
        name = r[0].strip()
        vals = [normalize_num(c) for c in r[1:] if normalize_num(c) is not None]
        if vals:
            out.append((name, vals[0]))
    return out


# ---------------------------------------------------------------------------
# reasoning 条件解析（通用中文财务条件 → 统一结构）
# ---------------------------------------------------------------------------
# 输出结构：{kind, metric_a, metric_b, op, target, up}
#   - value_change: metric_a 上升/下降/增加/减少（含同比）
#   - ratio_change: metric_a 与 metric_b 的比率/比例 上升/下降
#   - growth:       metric_a 增长率 op 数值（0 / 百分比）
#   - growth_compare: metric_a 增长率 op metric_b 增长率
#   - value:        metric_a op 数值（含"为正值/负值"→0）
#   - compare:      metric_a op metric_b（含"X比Y大/小"）
# op ∈ gt/lt/eq/gte/lte；target 为 float；up 为 bool。
_OP_MAP = {"大于等于": "gte", "小于等于": "lte", "大于": "gt", "小于": "lt", "等于": "eq"}
_CHANGE_MAP = {"上升": True, "增长": True, "增加": True, "下降": False, "减少": False}

_RE_RATIO_CHANGE = re.compile(r"^(.+?)与(.+?)的(?:比率|比例)(上升|下降|增加|减少)$")
_RE_GROWTH_CMP = re.compile(r"^(.+?)增长率(大于等于|小于等于|大于|小于|等于)(.+?)增长率$")
_RE_GROWTH_NUM = re.compile(r"^(.+?)增长率(大于等于|小于等于|大于|小于|等于)(-?\d+(?:\.\d+)?%?)$")
_RE_POS_NEG = re.compile(r"^(.+?)为(正|负)(?:值|数)$")
_RE_METRIC_CHANGE = re.compile(r"^(.+?)(?:同比)?(上升|增长|增加|下降|减少)$")
_RE_VALUE_NUM = re.compile(r"^(.+?)(大于等于|小于等于|大于|小于|等于)(-?\d+(?:\.\d+)?%?)$")
_RE_A_BI_B = re.compile(r"^(.+?)比(.+?)(大|小)$")
_RE_A_OP_B = re.compile(r"^(.+?)(大于等于|小于等于|大于|小于|等于)(.+)$")


def _parse_num(s: str) -> Optional[float]:
    """数值 target 解析：'10%'→0.1，'0'→0.0；解析失败返回 None。"""
    s = s.strip()
    pct = s.endswith("%") or s.endswith("％")
    if pct:
        s = s[:-1].strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return v / 100.0 if pct else v


def parse_condition(cond: str) -> Optional[Dict[str, Any]]:
    """条件文本 → 统一结构 {kind, metric_a, metric_b, op, target, up}；无法解析返回 None。

    支持句式（FinAR Table 8 验证集 + 通用扩展）：
    - X与Y的比率/比例 上升/下降          → ratio_change
    - X增长率 大于/小于/等于 Y增长率      → growth_compare
    - X增长率 大于/小于/等于 0 或 N%     → growth
    - X为正值/负值                       → value（target=0）
    - X上升/下降/增加/减少（含同比）      → value_change
    - X 大于/小于/等于 N 或 N%           → value
    - X比Y大/小 / X大于Y（Y 非数值）     → compare
    """
    c = cond.strip()
    m = _RE_RATIO_CHANGE.match(c)
    if m:
        return {"kind": "ratio_change", "metric_a": m.group(1).strip(),
                "metric_b": m.group(2).strip(), "up": _CHANGE_MAP[m.group(3)]}
    m = _RE_GROWTH_CMP.match(c)
    if m:
        return {"kind": "growth_compare", "metric_a": m.group(1).strip(),
                "metric_b": m.group(3).strip(), "op": _OP_MAP[m.group(2)]}
    m = _RE_GROWTH_NUM.match(c)
    if m:
        t = _parse_num(m.group(3))
        if t is not None:
            return {"kind": "growth", "metric_a": m.group(1).strip(),
                    "op": _OP_MAP[m.group(2)], "target": t}
    m = _RE_POS_NEG.match(c)
    if m:
        return {"kind": "value", "metric_a": m.group(1).strip(),
                "op": "gt" if m.group(2) == "正" else "lt", "target": 0.0}
    m = _RE_METRIC_CHANGE.match(c)
    if m:
        return {"kind": "value_change", "metric_a": m.group(1).strip(),
                "up": _CHANGE_MAP[m.group(2)]}
    m = _RE_VALUE_NUM.match(c)
    if m:
        t = _parse_num(m.group(3))
        if t is not None:
            return {"kind": "value", "metric_a": m.group(1).strip(),
                    "op": _OP_MAP[m.group(2)], "target": t}
    m = _RE_A_BI_B.match(c)
    if m:
        return {"kind": "compare", "metric_a": m.group(1).strip(),
                "metric_b": m.group(2).strip(),
                "op": "gt" if m.group(3) == "大" else "lt"}
    m = _RE_A_OP_B.match(c)
    if m:
        return {"kind": "compare", "metric_a": m.group(1).strip(),
                "metric_b": m.group(3).strip(), "op": _OP_MAP[m.group(2)]}
    return None


def find_metric_row(table_info: Dict[str, Any], metric: str) -> Optional[str]:
    """在报表行名中模糊匹配指标名，返回**行名**（calc 引擎 lookup 用行名匹配）。

    归一化统一「帐/账」（FinAR 行名与 GT 混用两种写法），避免无谓的未命中。
    匹配策略：先精确匹配，再"包含"匹配取**最短**行名
    （避免"负债合计"被误配到更长的"流动负债合计"，后者只是子串包含）。
    """
    norm = lambda s: re.sub(r"[\s，,、（）()]", "", s).replace("帐", "账")
    target = norm(metric)
    rows = table_info.get("row_names") or []
    if not target:
        return None
    for name in rows:
        if norm(name) == target:
            return name
    best, best_len = None, 10**9
    for name in rows:
        n = norm(name)
        if (n in target or target in n) and len(n) < best_len:
            best, best_len = name, len(n)
    return best


# ---------------------------------------------------------------------------
# 派生指标公式（确定性计算；条件中的比率/周转率等指标非报表直接行）
# 公式以 calc 程序表达：lookup 基础行 → 四则运算
# 口径对齐 FinAR-Bench 论文 Table 7（docs/eval/research/finar_bench_arxiv_html.txt）：
#   周转天数用 360（非 365）；ROE/ROA/各类周转率用平均余额（期初+期末）/2；
#   速动比率减 4 项；期间费用率=毛利率-净利率；应付账款周转率官方公式。
# ---------------------------------------------------------------------------
# 基础行候选名（按出现顺序匹配）
_BASE_ROWS = {
    "营业收入": ["营业总收入", "营业收入", "营业总收入(元)"],
    "营业成本": ["营业总成本", "营业成本", "营业总成本(元)"],
    "销售费用": ["销售费用"],
    "管理费用": ["管理费用"],
    "财务费用": ["财务费用"],
    "净利润": ["净利润", "归属于母公司所有者的净利润"],
    "归母净利润": ["归属于母公司所有者的净利润", "净利润"],  # Table 7: ROE 分子用归母净利
    "资产总额": ["资产总计", "总资产", "资产总额"],
    "负债总额": ["负债合计", "负债总计", "负债总额"],
    "股东权益": ["股东权益合计", "归属于母公司所有者权益合计", "所有者权益合计"],  # 权益乘数分母
    "归母权益": ["归属于母公司所有者权益合计", "股东权益合计"],  # Table 7: 产权比率/ROE 分母用归母
    "流动资产": ["流动资产合计"],
    "流动负债": ["流动负债合计"],
    "存货": ["存货"],
    "应收账款": ["应收账款", "应收帐款"],
    "应付账款": ["应付账款", "应付帐款"],
    "固定资产": ["固定资产净额", "固定资产"],
    "固定资产净额": ["固定资产净额", "固定资产"],
    "预付账款": ["预付帐款", "预付账款"],
    "一年内到期的非流动资产": ["一年内到期的非流动资产"],
    "其他流动资产": ["其他流动资产"],
    "经营现金流净额": ["经营活动现金流量净额"],
    "销售商品提供劳务收到的现金": ["销售商品提供劳务收到的现金"],
}


def _row_of(table_info: Dict[str, Any], base: str) -> Optional[str]:
    """基础行 → 报表行名。"""
    for cand in _BASE_ROWS.get(base, []):
        r = find_metric_row(table_info, cand)
        if r is not None:
            return r
    return None


def _lookup_step(row: Optional[str], period: str) -> Optional[Dict]:
    if row is None:
        return None
    return {"op": "lookup", "table": "t1", "row": row, "period": period}


def _remap_refs(prog: List[Dict], offset: int) -> List[Dict]:
    """程序段所有 ref 加 offset（拼接两段独立程序时重映射第二段的引用）。"""
    out = []
    for st in prog:
        s = dict(st)
        for k in ("a", "b"):
            v = s.get(k)
            if isinstance(v, dict) and "ref" in v:
                s[k] = {"ref": v["ref"] + offset}
        out.append(s)
    return out


class _Prog:
    """极简 calc 程序构造器：顺序追加步骤，返回每步的全局 ref。"""

    def __init__(self) -> None:
        self.steps: List[Dict[str, Any]] = []

    def add(self, st: Dict[str, Any]) -> int:
        self.steps.append(st)
        return len(self.steps) - 1

    def lookup(self, row: str, period: str) -> int:
        return self.add({"op": "lookup", "table": "t1", "row": row, "period": period})

    def bin(self, op: str, a: int, b: Any, label: Optional[str] = None) -> int:
        # 注意：calc 引擎把裸 int 解释为 1 基步骤索引，b 必须显式 {"ref": n} / {"lit": v}
        bb = {"ref": b} if isinstance(b, int) else b
        st: Dict[str, Any] = {"op": op, "a": {"ref": a}, "b": bb}
        if label:
            st["label"] = label
        return self.add(st)

    @staticmethod
    def lit(v: float) -> Dict[str, Any]:
        return {"lit": v}

    def avg(self, row: Optional[str], period: str, prev_period: Optional[str]) -> Optional[int]:
        """平均余额 = (本期 + 上期)/2；无上期（报表只给一列）退化为期末。"""
        if row is None:
            return None
        cur = self.lookup(row, period)
        if not prev_period:
            return cur
        prv = self.lookup(row, prev_period)
        return self.bin("div", self.bin("add", cur, prv), self.lit(2.0))


def _sorted_periods(table_info: Dict[str, Any]) -> List[str]:
    """年份列按年份升序排序（FinAR 表列序为 [最新, 更早]，如 [2023, 2022]；
    按年份排序后 last/prev 取 [-1]/[-2] 即最新/次新，避免方向颠倒）。"""
    periods = [c for c in (table_info.get("columns") or [])][1:]
    def year_key(p: str) -> str:
        m = re.search(r"(20\d{2})", str(p))
        return m.group(1) if m else str(p)
    return sorted(periods, key=year_key)


def build_derived_program(metric: str, table_info: Dict[str, Any], period: str) -> Optional[List[Dict]]:
    """派生指标 → calc 程序（lookup 基础行 + 四则运算）。返回 None 表示不支持。"""
    norm = re.sub(r"[\s，,、（）()]", "", metric).replace("帐", "账")
    periods = _sorted_periods(table_info)
    try:
        pi = periods.index(period)
    except ValueError:
        pi = -1
    prev = periods[pi - 1] if pi > 0 else None
    row = lambda k: _row_of(table_info, k)
    p = _Prog()

    def div_prog(n, d):
        return [n, d, {"op": "div", "a": {"ref": 0}, "b": {"ref": 1}}]

    if norm in ("资产负债率", "资产负责率"):
        n, d = row("负债总额"), row("资产总额")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    if norm in ("速动比率",):
        # Table 7: (流动资产-存货-预付账款-一年内到期的非流动资产-其他流动资产)/流动负债
        ra, ri, rl = row("流动资产"), row("存货"), row("流动负债")
        if all((ra, ri, rl)):
            i1 = p.bin("sub", p.lookup(ra, period), p.lookup(ri, period))
            for k in ("预付账款", "一年内到期的非流动资产", "其他流动资产"):
                rk = row(k)
                if rk:
                    i1 = p.bin("sub", i1, p.lookup(rk, period))
            rd = p.lookup(rl, period)
            return p.steps + [{"op": "div", "a": {"ref": i1}, "b": {"ref": rd}}]
    if norm in ("流动比率",):
        n, d = row("流动资产"), row("流动负债")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    if norm in ("权益乘数",):
        n, d = row("资产总额"), row("股东权益")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    if norm in ("销售毛利率", "毛利率"):
        rv, rc = row("营业收入"), row("营业成本")
        if rv and rc:
            a, b = p.lookup(rv, period), p.lookup(rc, period)
            s = p.bin("sub", a, b)
            return p.steps + [{"op": "div", "a": {"ref": s}, "b": {"ref": a}}]
    if norm in ("销售净利率", "净利率", "营业净利率"):
        n, d = row("净利润"), row("营业收入")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    if norm in ("总资产收益率", "总资产报酬率"):
        # Table 7: 净利润 / 平均总资产
        n, d = row("净利润"), row("资产总额")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("净资产收益率", "权益净利率"):
        # Table 7: 归母净利 / 平均归母权益
        n, d = row("归母净利润"), row("归母权益")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("总资产周转率", "资产周转率"):
        n, d = row("营业收入"), row("资产总额")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("流动资产周转率",):
        n, d = row("营业收入"), row("流动资产")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("固定资产周转率",):
        n, d = row("营业收入"), row("固定资产净额")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("应收账款周转率", "应收账款周转次数"):
        n, d = row("营业收入"), row("应收账款")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("应收账款周转天数",):
        # Table 7: 360 / 应收账款周转率
        base = build_derived_program("应收账款周转率", table_info, period)
        if base:
            return base + [{"op": "div", "a": {"lit": 360.0}, "b": {"ref": len(base) - 1}}]
    if norm in ("存货周转率", "存货周转次数"):
        n, d = row("营业成本"), row("存货")
        if n and d:
            rn, avg_d = p.lookup(n, period), p.avg(d, period, prev)
            if avg_d is not None:
                return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": avg_d}}]
    if norm in ("存货周转天数",):
        base = build_derived_program("存货周转率", table_info, period)
        if base:
            return base + [{"op": "div", "a": {"lit": 360.0}, "b": {"ref": len(base) - 1}}]
    if norm in ("应付账款周转率", "应付账款周转次数"):
        # Table 7: (期末存货+营业成本-期初存货) / 平均应付账款
        ri, rc, rp = row("存货"), row("营业成本"), row("应付账款")
        if ri and rc and rp:
            i_end = p.lookup(ri, period)
            c = p.lookup(rc, period)
            ap = p.avg(rp, period, prev)
            if ap is not None:
                if prev:
                    i_beg = p.lookup(ri, prev)
                    num = p.bin("sub", p.bin("add", i_end, c), i_beg)
                else:
                    num = p.bin("add", i_end, c)  # 无期初 → 近似 (期末+成本)
                return p.steps + [{"op": "div", "a": {"ref": num}, "b": {"ref": ap}}]
    if norm in ("应付账款周转天数",):
        base = build_derived_program("应付账款周转率", table_info, period)
        if base:
            return base + [{"op": "div", "a": {"lit": 360.0}, "b": {"ref": len(base) - 1}}]
    if norm in ("营业周期",):
        # Table 7: 存货周转天数 + 应收账款周转天数
        pa = build_derived_program("存货周转天数", table_info, period)
        pb = build_derived_program("应收账款周转天数", table_info, period)
        if pa and pb:
            pb_r = _remap_refs(pb, len(pa))
            return pa + pb_r + [{"op": "add", "a": {"ref": len(pa) - 1},
                                 "b": {"ref": len(pa) + len(pb) - 1}}]
    if norm in ("产权比率",):
        # Table 7: 负债总额 / 归母权益
        n, d = row("负债总额"), row("归母权益")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    if norm in ("期间费用率", "期间费用率(销售管理费用率)"):
        # Table 7: 期间费用率 = 毛利率 - 净利率
        gm = build_derived_program("销售毛利率", table_info, period)
        nm = build_derived_program("销售净利率", table_info, period)
        if gm and nm:
            nm_r = _remap_refs(nm, len(gm))
            return gm + nm_r + [{"op": "sub", "a": {"ref": len(gm) - 1},
                                 "b": {"ref": len(gm) + len(nm) - 1}}]
    if norm in ("经营活动现金流量净额与净利润的比例",):
        n, d = row("经营现金流净额"), row("净利润")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    if norm in ("销售商品提供劳务收到的现金与营业收入的比例",):
        n, d = row("销售商品提供劳务收到的现金"), row("营业收入")
        if n and d:
            rn, rd = p.lookup(n, period), p.lookup(d, period)
            return p.steps + [{"op": "div", "a": {"ref": rn}, "b": {"ref": rd}}]
    # 通用："X与Y的比例/比率" → div(X, Y)（X/Y 先查直接行，再查基础行）
    m = re.match(r"^(.+?)与(.+?)的(?:比例|比率)$", norm)
    if m:
        a, b = m.group(1), m.group(2)
        ra = _row_of(table_info, a) or find_metric_row(table_info, a)
        rb = _row_of(table_info, b) or find_metric_row(table_info, b)
        if ra and rb:
            ia, ib = p.lookup(ra, period), p.lookup(rb, period)
            return p.steps + [{"op": "div", "a": {"ref": ia}, "b": {"ref": ib}}]
    return None


def build_reasoning_program(cond: Dict[str, Any], table_info: Dict[str, Any]) -> Tuple[Optional[List[Dict]], str]:
    """条件（统一结构）→ calc 程序。返回 (program, err)。

    单位规避（calc 引擎 compare 要求两侧单位严格一致；常数 lit 无量纲）：
    - "X 与 0 比较"：用 sub(X, X) 构造同单位 0 参考；
    - 增长率 g=(v_t-v_{t-1})/v_{t-1}：精确除法（正确处理 v_{t-1}<0），
      与同单位参考比较（0 参考 = g-g；N 参考 = N*(v_{t-1}/v_{t-1})）；
    - 比率/派生指标：div 同单位得"倍"，比较两侧均为"倍"；
    - gte/lte：compare 取反（1 - v）。
    程序段拼接：第二段 ref 经 _remap_refs 重映射（各段独立 0 基构建）。
    """
    periods = _sorted_periods(table_info)  # 按年份升序：[-1]=最新期，[-2]=上期
    if len(periods) < 2:
        return None, "periods_lt_2"
    last, prev = periods[-1], periods[-2]
    kind = cond["kind"]

    def term_prog(metric: str, period: str) -> Tuple[Optional[List[Dict]], int, str]:
        """单期指标值程序 → (steps, result_ref, err)；直接行 → lookup，否则派生公式。"""
        row = find_metric_row(table_info, metric)
        if row is not None:
            return [{"op": "lookup", "table": "t1", "row": row, "period": period}], 0, ""
        prog = build_derived_program(metric, table_info, period)
        if prog:
            return prog, len(prog) - 1, ""
        return None, 0, f"metric_not_found:{metric}"

    def cmp_step(steps: List[Dict], a_ref: int, b: Any, op: str) -> int:
        """追加比较步骤（gte/lte 取反）。返回末步 ref。"""
        if op == "gte":
            steps.append({"op": "compare", "a": {"ref": a_ref}, "b": b, "cmp": "lt"})
            steps.append({"op": "sub", "a": {"lit": 1}, "b": {"ref": len(steps) - 1}})
            return len(steps) - 1
        if op == "lte":
            steps.append({"op": "compare", "a": {"ref": a_ref}, "b": b, "cmp": "gt"})
            steps.append({"op": "sub", "a": {"lit": 1}, "b": {"ref": len(steps) - 1}})
            return len(steps) - 1
        steps.append({"op": "compare", "a": {"ref": a_ref}, "b": b, "cmp": op})
        return len(steps) - 1

    if kind == "compare":
        a, b = cond["metric_a"], cond["metric_b"]
        ta, tb = term_prog(a, last), term_prog(b, last)
        if not ta[0] or not tb[0]:
            return None, f"metric_not_found:{a}/{b}"
        sa, ra, _ = ta
        sb, rb, _ = tb
        steps = list(sa) + _remap_refs(sb, len(sa))
        cmp_step(steps, ra, {"ref": len(sa) + rb}, cond["op"])
        return steps, ""

    if kind == "value":
        m, op, target = cond["metric_a"], cond["op"], cond.get("target", 0.0)
        row = find_metric_row(table_info, m)
        if row is not None:
            steps = [{"op": "lookup", "table": "t1", "row": row, "period": last}]
            if target == 0.0:
                # 同单位 0 参考（规避 calc compare 单位限制）
                steps.append({"op": "sub", "a": {"ref": 0}, "b": {"ref": 0}})
                cmp_step(steps, 0, {"ref": 1}, op)
            else:
                # 金额 vs 非 0 常数：calc 服务放宽单位比较后可过，否则 calc_semantic 跳过
                cmp_step(steps, 0, {"lit": target}, op)
            return steps, ""
        prog = build_derived_program(m, table_info, last)
        if prog:
            steps = list(prog)
            vref = len(steps) - 1
            if target == 0.0:
                steps.append({"op": "sub", "a": {"ref": vref}, "b": {"ref": vref}})
                cmp_step(steps, vref, {"ref": len(steps) - 1}, op)
            else:
                # N倍参考：N * (v/v)（派生值无量纲"倍"，与常数比较需同单位）
                steps.append({"op": "div", "a": {"ref": vref}, "b": {"ref": vref}})
                steps.append({"op": "mul", "a": {"lit": target}, "b": {"ref": len(steps) - 1}})
                cmp_step(steps, vref, {"ref": len(steps) - 1}, op)
            return steps, ""
        return None, f"metric_not_found:{m}"

    if kind == "value_change":
        m = cond["metric_a"]
        cmpv = "gt" if cond.get("up", True) else "lt"
        row = find_metric_row(table_info, m)
        if row is not None:
            return [{"op": "lookup", "table": "t1", "row": row, "period": last},
                    {"op": "lookup", "table": "t1", "row": row, "period": prev},
                    {"op": "compare", "a": {"ref": 0}, "b": {"ref": 1}, "cmp": cmpv}], ""
        pa, pb = build_derived_program(m, table_info, last), build_derived_program(m, table_info, prev)
        if pa and pb:
            pb_r = _remap_refs(pb, len(pa))
            return pa + pb_r + [{"op": "compare", "a": {"ref": len(pa) - 1},
                                 "b": {"ref": len(pa) + len(pb) - 1}, "cmp": cmpv}], ""
        return None, f"metric_not_found:{m}"

    if kind == "ratio_change":
        a, b = cond["metric_a"], cond["metric_b"]
        cmpv = "gt" if cond.get("up", True) else "lt"
        steps, ratio_refs = [], []
        for period in (last, prev):
            ta, tb = term_prog(a, period), term_prog(b, period)
            if not ta[0] or not tb[0]:
                return None, f"metric_not_found:{a}/{b}"
            sa, ra, _ = ta
            sb, rb, _ = tb
            a_base = len(steps)
            steps.extend(sa)
            b_base = len(steps)
            steps.extend(_remap_refs(sb, b_base))
            steps.append({"op": "div", "a": {"ref": a_base + ra},
                          "b": {"ref": b_base + rb}})
            ratio_refs.append(len(steps) - 1)
        cmp_step(steps, ratio_refs[0], {"ref": ratio_refs[1]}, cmpv)
        return steps, ""

    if kind == "growth":
        m, op = cond["metric_a"], cond["op"]
        target = float(cond.get("target", 0.0) or 0.0)
        ta, tb = term_prog(m, last), term_prog(m, prev)
        if not ta[0] or not tb[0]:
            return None, f"metric_not_found:{m}"
        sa, ra, _ = ta
        sb, rb, _ = tb
        steps = list(sa) + _remap_refs(sb, len(sa))
        v_cur = ra
        v_prev = len(sa) + rb
        # 增长率 g = (v_t - v_{t-1}) / v_{t-1}（精确口径，正确处理 v_{t-1}<0，
        # 如经营现金流为负；v_{t-1}=0 时除零由 calc 报错跳过，官方公式同样无定义）。
        # g 为"倍"（同单位相除），与同单位参考比较规避 calc compare 单位限制：
        #   0 参考 = g - g（0倍）；N 参考 = N * (v_{t-1}/v_{t-1})（N倍）。
        steps.append({"op": "sub", "a": {"ref": v_cur}, "b": {"ref": v_prev}})
        steps.append({"op": "div", "a": {"ref": len(steps) - 1}, "b": {"ref": v_prev}})
        g_ref = len(steps) - 1
        if target == 0.0:
            steps.append({"op": "sub", "a": {"ref": g_ref}, "b": {"ref": g_ref}})
            cmp_step(steps, g_ref, {"ref": len(steps) - 1}, op)
        else:
            steps.append({"op": "div", "a": {"ref": v_prev}, "b": {"ref": v_prev}})
            steps.append({"op": "mul", "a": {"lit": target}, "b": {"ref": len(steps) - 1}})
            cmp_step(steps, g_ref, {"ref": len(steps) - 1}, op)
        return steps, ""

    if kind == "growth_compare":
        a, b = cond["metric_a"], cond["metric_b"]
        segments = []
        for m in (a, b):
            t_cur, t_prev = term_prog(m, last), term_prog(m, prev)
            if not t_cur[0] or not t_prev[0]:
                return None, f"metric_not_found:{m}"
            sc, rc, _ = t_cur
            sp, rp, _ = t_prev
            seg = list(sc) + _remap_refs(sp, len(sc))
            vc = rc
            vp = len(sc) + rp
            seg.append({"op": "sub", "a": {"ref": vc}, "b": {"ref": vp}})
            seg.append({"op": "div", "a": {"ref": len(seg) - 1}, "b": {"ref": vp}})
            segments.append(seg)
        steps = segments[0] + _remap_refs(segments[1], len(segments[0]))
        cmp_step(steps, len(segments[0]) - 1,
                 {"ref": len(segments[0]) + len(segments[1]) - 1}, cond["op"])
        return steps, ""

    return None, f"unsupported_kind:{kind}"


def eval_reasoning(client, inst: Dict[str, Any], table_info: Dict[str, Any]) -> Dict[str, Any]:
    """reasoning 任务：逐条件确定性计算 → 0/1 对比 GT。"""
    conds = inst.get("conditions") or []
    # conditions 是 markdown 表（| 序号 | 条件 |）→ 解析
    if isinstance(conds, str):
        cond_rows = md_table_to_rows(conds)
        conds = [{"序号": r[0].strip(), "条件": r[1].strip()}
                 for r in cond_rows[1:] if len(r) >= 2 and r[0].strip().isdigit()]
    gt_rows = md_table_to_rows(inst.get("ground_truth") or "")
    gt_map: Dict[int, int] = {}
    for r in gt_rows[1:]:
        if r and r[0].strip().isdigit():
            gt_map[int(r[0])] = int(r[1]) if len(r) > 1 and r[1].strip().isdigit() else -1
    correct, total, parsed = 0, len(conds), 0
    details = []
    for c in conds:
        idx = int(c.get("序号", c.get("seq", -1)))
        text = c.get("条件", c.get("condition", ""))
        cond = parse_condition(text)
        if cond is None:
            details.append({"idx": idx, "text": text, "status": "unparsed", "pred": None, "gt": gt_map.get(idx)})
            continue
        prog, err = build_reasoning_program(cond, table_info)
        if prog is None:
            details.append({"idx": idx, "text": text, "status": err, "pred": None, "gt": gt_map.get(idx)})
            continue
        steps, st = run_calc(client, prog, table_info["table_md"])
        if st != "success" or not steps:
            details.append({"idx": idx, "text": text, "status": st, "pred": None, "gt": gt_map.get(idx)})
            continue
        last = steps[-1]
        pred = normalize_num(last.get("value") if isinstance(last, dict) else last)
        pred_bool = 1 if (pred is not None and pred > 0) else 0
        parsed += 1
        ok = pred_bool == gt_map.get(idx)
        if ok:
            correct += 1
        details.append({"idx": idx, "text": text, "status": "ok", "pred": pred_bool,
                        "gt": gt_map.get(idx), "hit": ok, "value": pred})
    # 官方口径 P/R：预测集 = 已解析并给出 0/1 判断的条件；
    # P = 命中/已解析（预测集内精度），R = 命中/全部条件（覆盖），F1 调和。
    p = correct / parsed if parsed else None
    r = correct / total if total else None
    f1 = (2 * p * r / (p + r)) if (p is not None and r is not None and p + r > 0) else None
    return {"total": total, "parsed": parsed, "correct": correct,
            "accuracy": r, "precision": p, "recall": r, "f1": f1,
            "gt": gt_map, "details": details}


# ---------------------------------------------------------------------------
# 单任务评测（indicator 拆条 / reasoning），供并发池调用
# ---------------------------------------------------------------------------
def eval_indicator_metric(comp: Dict[str, Any], inst: Dict[str, Any], table_info: Dict[str, Any],
                          metric: str, gt_val: float, n_metrics: int,
                          ds_cfg: Dict[str, str], qa: Dict[str, Any], client) -> Dict[str, Any]:
    """indicator 拆条：单个指标独立 NL2Program → calc → 取值（失败只影响该指标）。"""
    prompt = build_user_prompt_finar_single(inst.get("task", ""), table_info, metric)
    prog, err = llm_nl2program(prompt, ds_cfg, LLM_MAX_TOKENS, qa["deepseek_temperature"])
    status, pred = err or "", None
    if prog is not None:
        verr = validate_program_client(prog)
        if verr:
            status = f"schema:{verr[:60]}"
        else:
            steps, calc_status = run_calc(client, prog, table_info["table_md"])
            if calc_status != "success" or not steps:
                status = calc_status or "no_steps"
            else:
                pred = normalize_num(steps[-1].get("value") if isinstance(steps[-1], dict) else steps[-1])
    hit, rel = False, None
    if pred is not None and gt_val is not None:
        rel = abs(pred - gt_val) / max(1.0, abs(gt_val))
        hit = rel <= qa["em_rel_tol"] + qa["em_abs_tol"] / max(1.0, abs(gt_val))
    return {"task_id": inst["task_id"], "task_type": "indicator",
            "company": comp.get("company", ""), "task": (inst.get("task") or "")[:120],
            "metric": metric, "gt": gt_val, "pred": pred, "hit": hit, "rel_err": rel,
            "status": status or ("ok" if pred is not None else "no_steps"),
            "n_metrics": n_metrics}


def eval_unit(unit: Tuple[str, Any], ds_cfg: Dict[str, str], qa: Dict[str, Any], client) -> Optional[Dict[str, Any]]:
    """并发池单元：indicator 单指标 或 reasoning 整任务。"""
    kind, payload = unit
    if kind == "indicator_metric":
        comp, inst, table_info, metric, gt_val, n = payload
        return eval_indicator_metric(comp, inst, table_info, metric, gt_val, n, ds_cfg, qa, client)
    comp, inst, table_info = payload
    r = eval_reasoning(client, inst, table_info)
    r.update({"task_id": inst["task_id"], "task_type": "reasoning",
              "company": comp.get("company", ""), "task": (inst.get("task") or "")[:80]})
    return r


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="FinAR-Bench 完整评测（indicator 拆条计算 + reasoning 推理）")
    ap.add_argument("--split", default="dev", choices=["dev", "test"], help="评测集（默认 dev）")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 家公司（调试）")
    ap.add_argument("--max-workers", type=int, default=8,
                    help="并发任务数（指标级/推理任务并发调 DeepSeek+calc，默认 8）")
    ap.add_argument("--theta", type=float, default=0.0,
                    help="item 级 RMS 数值相对误差阈值（默认 0=精确匹配，官方主结果口径；"
                         "可用 0.01/0.05 等做容差消融）")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    finar = load_finar(FINAR_DEV if args.split == "dev" else FINAR_TEST)
    if args.limit:
        finar = finar[: args.limit]

    ds_cfg = get_deepseek_config()
    qa = load_config()["qa_eval"]
    client = get_parse_client()

    # ---- 任务扁平化：indicator 拆成指标级 unit（复用同一线程池，无嵌套）----
    units: List[Tuple[str, Any]] = []
    for comp in finar:
        table_info = table_to_calc_input(comp.get("table") or "")
        for inst in comp.get("instances", []):
            ttype = inst.get("task_type")
            if ttype == "indicator":
                gt = gt_metrics(inst.get("ground_truth") or "")
                for name, val in gt:
                    units.append(("indicator_metric", (comp, inst, table_info, name, val, len(gt))))
            elif ttype == "reasoning":
                units.append(("reasoning", (comp, inst, table_info)))
    print(f"[finar-bench] 任务单元总数：{len(units)}（indicator 按指标拆条 + reasoning），"
          f"并发 {args.max_workers}", flush=True)
    results: List[Dict[str, Any]] = []
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
        futs = {ex.submit(eval_unit, u, ds_cfg, qa, client): idx
                for idx, u in enumerate(units)}
        for fut in as_completed(futs):
            r = fut.result()
            if r is not None:
                results.append(r)
            done += 1
            if done % 20 == 0 or done == len(units):
                el = time.time() - t0
                rate = done / el if el > 0 else 0.0
                eta = (len(units) - done) / rate if rate > 0 else 0.0
                print(f"[进度 {done}/{len(units)} ({done / len(units) * 100:.0f}%) "
                      f"用时 {el / 60:.1f}min 预计剩余 {eta / 60:.1f}min]", flush=True)
    client.close()

    # ---- indicator 指标级结果 → 按 task_id 聚合（per_task 结构保持兼容）----
    ind_metrics = [r for r in results if r["task_type"] == "indicator"]
    rea = [r for r in results if r["task_type"] == "reasoning"]
    by_task: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for m in ind_metrics:
        by_task[m["task_id"]].append(m)
    ind: List[Dict[str, Any]] = []
    for tid, ms in by_task.items():
        ms_sorted = sorted(ms, key=lambda x: x["metric"])
        gt_points = [(m["metric"], m["gt"]) for m in ms_sorted]
        pred_points = [(m["metric"], m["pred"]) for m in ms_sorted if m.get("pred") is not None]
        item_pr = rms_pr(pred_points, gt_points, theta=args.theta)
        em = sum(1 for m in ms_sorted if m["hit"]) / len(ms_sorted) if ms_sorted else None
        bad = sorted({m["status"] for m in ms_sorted if m["status"] != "ok"})
        ind.append({
            "task_id": tid, "task_type": "indicator",
            "company": ms_sorted[0]["company"], "task": ms_sorted[0]["task"],
            "status": "ok" if not bad else ";".join(bad)[:200],
            "metrics": [{"metric": m["metric"], "gt": m["gt"], "pred": m["pred"],
                         "rel_err": m.get("rel_err"), "hit": m["hit"], "status": m["status"]}
                        for m in ms_sorted],
            "em": em, "item_pr": item_pr, "n_metrics": ms_sorted[0]["n_metrics"],
        })

    def _agg(lst):
        """空列表安全聚合。"""
        return aggregate_pr(lst) if lst else {"p": 0.0, "r": 0.0, "f1": 0.0,
                                              "n_pred": 0, "n_gt": 0, "n_hit": 0}

    summary = {
        "generated_at": timestamp_str(), "split": args.split, "companies": len(finar),
        "theta": args.theta,
        "indicator": {"n": len(ind),
                      "em": sum(r["em"] for r in ind if r["em"] is not None) / len(ind) if ind else None,
                      "item_pr": _agg([r["item_pr"] for r in ind]),
                      "item_pr_by_size": {
                          str(sz): _agg([r["item_pr"] for r in ind if r["n_metrics"] == sz])
                          for sz in sorted({r["n_metrics"] for r in ind})},
                      "per_metric_em": None,
                      "per_metric_status": None,
                      "per_fail_metrics": None},
        "reasoning": {"n": len(rea),
                      "accuracy": sum(r["accuracy"] for r in rea if r["accuracy"] is not None) / len(rea) if rea else None,
                      "precision": sum(r["precision"] for r in rea if r["precision"] is not None) / len(rea) if rea else None,
                      "recall": sum(r["recall"] for r in rea if r["recall"] is not None) / len(rea) if rea else None,
                      "f1": sum(r["f1"] for r in rea if r["f1"] is not None) / len(rea) if rea else None,
                      "parsed_ratio": sum(r["parsed"] for r in rea) / sum(r["total"] for r in rea) if rea else None},
    }
    # per_metric EM（任务级聚合后）
    if ind:
        pm = {}
        for r in ind:
            for m in r["metrics"]:
                pm.setdefault(m["metric"], []).append(m["hit"])
        summary["indicator"]["per_metric_em"] = {
            k: round(sum(v) / len(v), 4) for k, v in sorted(pm.items(), key=lambda x: -sum(x[1]) / len(x[1]))}
    # ---- keep 增强：指标级 status 分布 + 按失败类型的指标统计 ----
    if ind_metrics:
        pm_status = Counter(m["status"].split(":")[0] for m in ind_metrics)
        summary["indicator"]["per_metric_status"] = dict(pm_status)
        fail_metrics: Dict[str, Counter] = defaultdict(Counter)
        for m in ind_metrics:
            if m["status"] != "ok":
                fail_metrics[m["status"].split(":")[0]][m["metric"]] += 1
        summary["indicator"]["per_fail_metrics"] = {
            k: dict(v.most_common(10)) for k, v in fail_metrics.items()}

    report = {"meta": {"module": "finar-bench", "note": "FinAR-Bench dev/test 完整评测："
                          "indicator 用 NL2Program+calc 确定性计算（GT 报表输入，隔离检索），"
                          "indicator 按指标拆条生成（单指标独立程序，失败只影响该指标，"
                          "规避长程序截断与多指标步骤对齐失败）；reasoning 用条件模板+calc 确定性判断；"
                          "fact 检索命中见 eval_retrieval；"
                          "item_pr 为官方口径 RMS P/R（θ=args.theta，τ=1，匈牙利匹配）"},
              "summary": summary, "per_task": ind + rea}
    out = Path(args.out) if args.out else out_path("finar_dir", f"finar-{args.split}-{timestamp_str()}.json")
    write_json_report(out, report)

    print("\n=== FinAR-Bench 评测汇总 ===")
    ip = summary["indicator"]["item_pr"]
    print(f"  indicator 任务: n={summary['indicator']['n']} "
          f"任务EM={summary['indicator']['em']:.4f} "
          f"itemP/R/F1(θ={args.theta})={ip['p']:.4f}/{ip['r']:.4f}/{ip['f1']:.4f}")
    if summary["indicator"]["per_metric_status"]:
        sts = summary["indicator"]["per_metric_status"]
        print(f"  指标级 status: " + ", ".join(f"{k}={v}" for k, v in sorted(sts.items())))
    rp = summary["reasoning"]
    print(f"  reasoning 任务: n={rp['n']} "
          f"P={rp['precision']:.4f} R={rp['recall']:.4f} F1={rp['f1']:.4f} "
          f"解析率={rp['parsed_ratio']:.4f}")
    print(f"  报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
