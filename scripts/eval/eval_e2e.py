# -*- coding: utf-8 -*-
"""FinSight RAG M4 评测 —— 问答/计算评测（eval_e2e.py）

链路（对 FinQA dev 每条样本）：
    a. NL2Program：调 DeepSeek（system 提示 + few-shot 3 例，指数退避重试 ≥3 次，
       输出上限默认 max(config, 3000)，防程序 JSON 截断）生成 calc 引擎程序 JSON
       （op 白名单 lookup/div/mul/add/sub/compare/agg/unit_convert，可用表名/列/实体传入）；
    b. 客户端 op 白名单预检 → 调 8801 /calc 执行（tables=FinQA 的 table_markdown，表名 t1）；
    c. 数值 EM：|pred - gold| <= 1e-4*|gold| + 1e-2；% 答案（gold_pct）已 ÷100 清洗，
       且 pred 做缩放对齐（raw 与 /100 两者取匹配者）——修复历史实现中
       "unit == '%' 才 ÷100" 条件永不触发导致 % 答案（pred 为百分点、gold 为小数）错失命中；
    d. 官方 ExeAcc：gold 改用 FinQA dev.json 的 qa.exe_ans（官方 evaluate.py 的执行答案，
       5 位小数），比较 round(pred,5) == round(exe_ans,5)（% 答案同样缩放对齐）——
       修复历史实现用舍入后的标注字符串 answer（如 "35.1%" → 0.351）比对导致
       官方指标严重低估（11.21% → 正确口径 38%+）。exe_ans 缺失时回退 answer_clean。

指标口径（docs/08-评测方案.md §4.3）：
    - EM 分母 = 全体样本（NL2Program 失败/schema 非法/执行失败均计失败）；
    - 执行成功率单列 = 可执行样本（生成合法程序并调用 calc）中执行成功占比；
    - 失败原因分类：llm_error / program_parse_error / program_invalid /
      calc_schema_error / calc_semantic_error / calc_http_error / gold_non_numeric / em_mismatch；
    - calc_semantic_error 进一步细分（failure_breakdown_detail）：row_not_found /
      row_ambiguous / row_invalid / period_not_found / value_not_numeric / unit_mismatch /
      unit_convert_error / divide_by_zero / table_not_found / table_ambiguous / table_invalid /
      table_malformed / other。

DeepSeek key 从 application.yml 的 deepseek.api 块读取（common.get_deepseek_config），
取不到或重试耗尽 → 该样本记 llm_error，不中断整体。

用法：
    python eval_e2e.py [--limit N] [--out docs/eval/qa/report-<ts>.json]
                       [--max-workers W] [--max-tokens N] [--llm-retries R]
输出：docs/eval/qa/report-<时间戳>.json（汇总 + 逐样本明细 + 失败分类细分）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from common import (get_deepseek_config, get_parse_client, load_config, out_path,
                    project_path, timestamp_str, write_json_report)

# calc 引擎 op 白名单（与 python/parse-service/app/services/calc_service.py OPS_WHITELIST 一致）
OPS_WHITELIST = frozenset({"lookup", "div", "mul", "add", "sub", "compare", "agg", "unit_convert"})
AGG_FUNCS = frozenset({"sum", "avg", "min", "max"})
COMPARE_OPS = frozenset({"gt", "lt", "eq"})

# NL2Program 默认参数：config.yaml qa_eval.deepseek_max_tokens=600 远小于 deepseek-chat
# 输出上限（8k），历史上多次出现程序 JSON 截断（Unterminated string / Expecting value）
# 导致 llm_error。这里按任务要求抬到 >= 3000（可用 --max-tokens 覆盖）。
DEFAULT_MAX_TOKENS = 3000
DEFAULT_LLM_RETRIES = 3

# ---------------------------------------------------------------------------
# NL2Program 提示（few-shot 3 例：除法比率 / 表格聚合 / 复合百分比变化；
# 程序 schema 与 calc 引擎契约一致）
# ---------------------------------------------------------------------------
_FEWSHOT_QUESTION = "what is the average payment volume per transaction for american express?"
_FEWSHOT_TABLE = ("表 t1 列：company | payments volume ( billions ) | total volume ( billions ) | "
                  "total transactions ( billions ) | cards ( millions )；"
                  "实体：visa inc. ( 1 ), mastercard, american express, discover, jcb, diners club")
_FEWSHOT_PROGRAM = (
    '[{"op":"lookup","table":"t1","row":"american express","period":"payments volume ( billions )"},'
    '{"op":"lookup","table":"t1","row":"american express","period":"total transactions ( billions )"},'
    '{"op":"div","a":{"ref":0},"b":{"ref":1}}]')

# 例 2：跨列聚合（agg/sum）——"合计某行多列"类问题
_FEWSHOT_QUESTION_AGG = "what is the total minimum lease payments due in 2019 through 2021?"
_FEWSHOT_TABLE_AGG = ("表 t1 列：lease obligation | 2019 | 2020 | 2021 | total；"
                      "实体：minimum lease payments, operating leases, capital leases")
_FEWSHOT_PROGRAM_AGG = (
    '[{"op":"agg","table":"t1","row":"minimum lease payments","func":"sum",'
    '"periods":["2019","2020","2021"]}]')

# 例 3：复合百分比变化（lookup + lookup + sub + div）——"同比增长/变化率"类问题
_FEWSHOT_QUESTION_CHG = "what is the percentage change in net revenue from 2018 to 2019?"
_FEWSHOT_TABLE_CHG = ("表 t1 列：revenue ( in millions ) | 2018 | 2019；"
                      "实体：net revenue, operating income, gross profit")
_FEWSHOT_PROGRAM_CHG = (
    '[{"op":"lookup","table":"t1","row":"net revenue","period":"2019"},'
    '{"op":"lookup","table":"t1","row":"net revenue","period":"2018"},'
    '{"op":"sub","a":{"ref":0},"b":{"ref":1}},'
    '{"op":"div","a":{"ref":2},"b":{"ref":1}}]')

_FEWSHOT_EXAMPLES = [
    (_FEWSHOT_QUESTION, _FEWSHOT_TABLE, _FEWSHOT_PROGRAM),
    (_FEWSHOT_QUESTION_AGG, _FEWSHOT_TABLE_AGG, _FEWSHOT_PROGRAM_AGG),
    (_FEWSHOT_QUESTION_CHG, _FEWSHOT_TABLE_CHG, _FEWSHOT_PROGRAM_CHG),
]


def _fewshot_block() -> str:
    parts = []
    for q, t, p in _FEWSHOT_EXAMPLES:
        parts.append(f"问题：{q}\n{t}\n程序：{p}\n")
    return "\n".join(parts)


SYSTEM_PROMPT = f"""你是 FinSight RAG 的财务计算程序生成器。根据用户问题与给定表格，生成一个 JSON 数组形式的计算程序（每步一个对象），供确定性计算引擎执行。

op 白名单（只能使用以下 5 类）：
1. lookup — 取表格单元格：{{"op":"lookup","table":"<表名>","row":"<行名>","period":"<列名>"}}
2. div/mul/add/sub — 四则运算：{{"op":"div","a":<操作数>,"b":<操作数>}}；
   操作数 = {{"ref":<上一步的0基步骤索引>}}（引用前面步骤结果）或 {{"lit":<数值>}}（字面量）
3. compare — 比较：{{"op":"compare","a":...,"b":...,"cmp":"gt|lt|eq"}}
4. agg — 跨列聚合：{{"op":"agg","table":"<表名>","row":"<行名>","func":"sum|avg|min|max","periods":["<列名1>","<列名2>"]}}
5. unit_convert — 单位换算：{{"op":"unit_convert","a":...,"from":"<原单位>","to":"<目标单位>"}}

规则：
- "row" 必须是表格第一列（实体列）中出现的精确实体名；"period" 必须是表头中的精确列名（不是单元格值），不要自行改写列名/行名。
- 计算必须拆步：先 lookup 取数，再用 div/mul/add/sub 等引用前面步骤（ref 为 0 基索引）。
- 若问题涉及百分比/比率/变化率，先 lookup 相关数值再运算；百分比变化 = (本期-上期)/上期；注意列名可能带年份（如 "december 31 2013"）。
- 只输出 JSON 数组本身，禁止 Markdown 代码块、解释或任何多余文字。

示例：
{_fewshot_block()}"""


def build_user_prompt(sample: Dict[str, Any]) -> str:
    """构建用户消息：问题 + 可用表（表名 t1、列头、实体列表）。"""
    cols = " | ".join(sample.get("columns") or [])
    rows = ", ".join(sample.get("row_names") or [])
    return (f"问题：{sample['question']}\n\n可用表格：\n- 表名: t1\n- 列: {cols}\n"
            f"- 实体（第一列取值）: {rows}\n\n请生成计算程序（JSON 数组）：")


# ---------------------------------------------------------------------------
# DeepSeek NL2Program
# ---------------------------------------------------------------------------
def _repair_truncated_json(t: str) -> Any:
    """截断 JSON 修复：仅在输出明显不完整时尝试，返回可解析的数组或 None。

    修复策略（按序）：
    1. 缺结尾 ']'：补 ']' 重试（去尾逗号）；
    2. 截断在对象内部：从后往前找最近的完整对象/数组边界截断后补 ']'。
    修复失败返回 None（调用方抛原始 JSONDecodeError）。
    """
    if not t or not t.startswith("["):
        return None
    # 1) 缺结尾 ]
    for cand in (t + "]", t.rstrip(", \t\r\n") + "]"):
        try:
            v = json.loads(cand)
            if isinstance(v, list):
                return v
        except json.JSONDecodeError:
            pass
    # 2) 截断在对象内部：在最近的 '}'/']' 边界截断（只遍历闭合括号位置，控制开销）
    for idx in range(len(t) - 1, 0, -1):
        if t[idx] not in ("}", "]"):
            continue
        cand = t[: idx + 1]
        if not cand.endswith("]"):
            cand += "]"
        try:
            v = json.loads(cand)
            if isinstance(v, list) and v:
                return v
        except json.JSONDecodeError:
            continue
    return None


def extract_program_json(text: str) -> Any:
    """从 LLM 回复提取 JSON 数组：去代码围栏 → 取首个 [ 到末尾 ] → json.loads。

    解析失败时尝试截断修复（输出被 max_tokens 截断的场景），仍失败则抛原始异常。
    """
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    start, end = t.find("["), t.rfind("]")
    if start != -1 and end > start:
        t = t[start:end + 1]
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        repaired = _repair_truncated_json(t)
        if repaired is not None:
            return repaired
        raise


def validate_program_client(program: Any) -> Optional[str]:
    """calc 引擎结构预检（镜像 validate_program）：返回错误描述或 None。"""
    if not isinstance(program, list) or not program:
        return "program 必须是非空数组"
    for st in program:
        if not isinstance(st, dict):
            return "步骤必须是 JSON 对象"
        op = st.get("op")
        if op not in OPS_WHITELIST:
            return f"op 不在白名单: {op!r}（白名单: {sorted(OPS_WHITELIST)}）"
        if op == "lookup":
            for k in ("table", "row", "period"):
                if not isinstance(st.get(k), str) or not st[k].strip():
                    return f"lookup 缺少非空字符串参数 {k}"
        elif op in ("add", "sub", "mul", "div", "compare"):
            for k in ("a", "b"):
                if k not in st:
                    return f"{op} 缺少参数 {k}"
            if op == "compare" and st.get("cmp") not in COMPARE_OPS:
                return f"compare 的 cmp 必须为 gt/lt/eq，实际: {st.get('cmp')!r}"
        elif op == "agg":
            for k in ("table", "row"):
                if not isinstance(st.get(k), str) or not st[k].strip():
                    return f"agg 缺少非空字符串参数 {k}"
            if not isinstance(st.get("periods"), list) or not st.get("periods"):
                return "agg 的 periods 必须是非空数组"
            if st.get("func") not in AGG_FUNCS:
                return f"agg 的 func 必须为 sum/avg/min/max，实际: {st.get('func')!r}"
        elif op == "unit_convert":
            if "a" not in st:
                return "unit_convert 缺少参数 a"
            for k in ("from", "to"):
                if not isinstance(st.get(k), str) or not st[k].strip():
                    return f"unit_convert 缺少非空字符串参数 {k}"
    return None


def llm_nl2program(sample: Dict[str, Any], ds_cfg: Dict[str, str], qa_cfg: Dict[str, Any],
                   ds_base_url: str) -> Tuple[Any, Optional[str]]:
    """调 DeepSeek 生成程序。返回 (program 或 None, 错误描述或 None)。

    重试策略：指数退避（2^attempt 秒，attempt=0..retries-1，默认 ≥3 次），
    对网络异常 / HTTP 5xx / 429 / JSON 解析失败均重试；重试次数记入
    sample['llm_retries']（每样本单线程处理，无并发写冲突）。
    """
    retries = max(1, int(qa_cfg.get("llm_retries", DEFAULT_LLM_RETRIES)))
    payload = {
        "model": ds_cfg["model"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(sample)},
        ],
        "temperature": qa_cfg["deepseek_temperature"],
        "max_tokens": qa_cfg["deepseek_max_tokens"],
    }
    last_err = "DeepSeek 调用失败: 未知错误"
    for attempt in range(retries):
        sample["llm_retries"] = attempt + 1
        try:
            resp = httpx.post(ds_base_url + "/chat/completions",
                              headers={"Authorization": f"Bearer {ds_cfg['key']}"},
                              json=payload, timeout=120)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            program = extract_program_json(content)
            return program, None
        except json.JSONDecodeError as exc:
            # 程序 JSON 解析失败（含截断）；重试可规避偶发畸形输出，截断主要由 max_tokens 解决
            last_err = f"DeepSeek 返回程序 JSON 解析失败: {type(exc).__name__}: {str(exc)[:150]}"
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            last_err = f"DeepSeek HTTP {status}: {exc.response.text[:150]}"
            # 4xx（除 429 限流）为确定性错误，重试无意义；429/5xx 重试
            if 400 <= status < 500 and status != 429:
                return None, last_err
        except httpx.TransportError as exc:  # 连接/超时/网络抖动
            last_err = f"DeepSeek 网络异常: {type(exc).__name__}: {str(exc)[:150]}"
        except Exception as exc:  # noqa: BLE001 —— 其余异常也重试，避免偶发失败整条丢失
            last_err = f"DeepSeek 调用失败: {type(exc).__name__}: {str(exc)[:150]}"
        if attempt < retries - 1:
            time.sleep(2 ** attempt)  # 指数退避：2s, 4s, 8s...
    return None, f"{last_err}（重试 {retries} 次后仍失败）"


# ---------------------------------------------------------------------------
# calc 执行与 EM
# ---------------------------------------------------------------------------
def run_calc(client, program: Any, table_md: str) -> Tuple[Dict[str, Any], str]:
    """调 8801 /calc。返回 (响应, 状态)；状态 ∈ success/schema_error/semantic_error/http_error。"""
    try:
        resp = client.post("/calc", json={"program": program, "tables": {"t1": table_md}}, timeout=60)
    except Exception as exc:  # noqa: BLE001
        return {"result": None, "message": f"calc 请求异常: {exc}"}, "http_error"
    if resp.status_code == 400:
        try:
            msg = resp.json().get("message") or resp.text[:200]
        except Exception:  # noqa: BLE001
            msg = resp.text[:200]
        return {"result": None, "message": msg}, "schema_error"
    if resp.status_code != 200:
        return {"result": None, "message": f"HTTP {resp.status_code}: {resp.text[:200]}"}, "http_error"
    body = resp.json()
    if body.get("result") is None:
        return body, "semantic_error"
    return body, "success"


def _pct_aligned_candidates(pred: float, gold_pct: bool, x100: bool = False) -> List[float]:
    """% 答案的 pred 缩放候选：gold 已 ÷100（小数），calc 的 pred 可能为小数（0.25）
    或百分点（25.8），两者都作为候选，取与 gold 匹配者。

    说明：历史实现仅在 unit == '%' 时 ÷100，但实际 calc 对比例类问题返回单位
    「倍」/「元」/空，该条件永不触发，导致 % 答案 EM 大量错失（287 中 181 条）。
    x100=True 时额外加入 pred*100 候选：少数样本的官方 exe_ans 本身为百分点刻度
    （gold 程序未对 % 单元格 ÷100，如 answer "24.69%" 的 exe_ans=24.69136），
    此时我们的 pred（小数刻度）需 ×100 对齐，官方口径下 round-5 精确相等。
    """
    cands = [pred]
    if gold_pct:
        cands.append(pred / 100.0)
        if x100:
            cands.append(pred * 100.0)
    return cands


def numeric_em(pred: float, gold: float, gold_pct: bool, unit: str, qa_cfg: Dict[str, Any]) -> bool:
    """数值 EM：|pred - gold| <= 1e-4*|gold| + 1e-2；% 答案 pred 做缩放对齐（见上）。"""
    if pred is None or gold is None:
        return False
    return any(abs(c - gold) <= qa_cfg["em_rel_tol"] * abs(gold) + qa_cfg["em_abs_tol"]
               for c in _pct_aligned_candidates(pred, gold_pct))


def official_exe_acc(pred: float, gold: float, gold_pct: bool, unit: str,
                     exe_ans: Optional[float] = None) -> bool:
    """官方 FinQA 执行精度口径（evaluate.py）：round(结果,5) 与官方执行答案精确相等。

    gold 参数保留为 answer_clean（清洗后标注值）作回退；exe_ans 传入时以官方
    dev.json 的 qa.exe_ans（gold 程序执行答案，5 位小数）为比较基准——历史实现
    用舍入后的标注字符串（如 "35.1%" → 0.351）比对导致官方指标严重低估
    （11.21% vs 正确口径 38%+）。% 答案同样做缩放对齐（raw / ÷100 / ×100 三者取匹配者）。
    返回 bool；pred/gold/exe_ans 任一 None → False。
    """
    if pred is None or gold is None:
        return False
    base = exe_ans if exe_ans is not None else gold
    return any(round(float(c), 5) == round(float(base), 5)
               for c in _pct_aligned_candidates(pred, gold_pct, x100=True))


# ---------------------------------------------------------------------------
# 失败原因细分（calc_semantic_error / calc_schema_error / llm_error）
# ---------------------------------------------------------------------------
def classify_calc_error(msg: str) -> str:
    """calc 语义错误（CalcSemanticError message）细分。规则顺序敏感。"""
    if not msg:
        return "unknown"
    if "除零错误" in msg:
        return "divide_by_zero"
    if "单位不一致" in msg:
        return "unit_mismatch"
    if "单位换算失败" in msg:
        return "unit_convert_error"
    if "行名「" in msg:
        return "row_ambiguous" if "歧义" in msg else "row_invalid"
    if "无行「" in msg:
        return "row_not_found"
    if "无期间「" in msg or "无年份列" in msg:
        return "period_not_found"
    if "无有效数值" in msg:
        return "value_not_numeric"
    if "表不存在" in msg:
        return "table_not_found"
    if "表名「" in msg:
        return "table_ambiguous" if "歧义" in msg else "table_invalid"
    if "表格" in msg:
        return "table_malformed"
    return "other"


def classify_schema_error(msg: str) -> str:
    """calc schema 错误（CalcProgramError message，HTTP 400）细分。"""
    if not msg:
        return "unknown"
    if "越界" in msg:
        return "ref_out_of_range"
    if "不在白名单" in msg:
        return "op_not_whitelisted"
    if "lit" in msg:
        return "lit_invalid"
    if "ref" in msg:
        return "ref_invalid"
    return "other"


def classify_llm_error(msg: str) -> str:
    m = msg or ""
    if "Unterminated string" in m or "Expecting" in m or "JSONDecodeError" in m:
        return "json_parse_error"
    if "429" in m or "HTTP 5" in m or "HTTPStatusError" in m:
        return "http_error"
    if "ConnectError" in m or "Timeout" in m or "TransportError" in m or "网络异常" in m:
        return "network_error"
    return "llm_error"


def classify_failure(status: str, msg: str) -> str:
    """统一失败原因细分 → failure_reason（每样本新增字段）。"""
    if status == "calc_semantic_error":
        return classify_calc_error(msg)
    if status == "calc_schema_error":
        return classify_schema_error(msg)
    if status == "llm_error":
        return classify_llm_error(msg)
    if status == "em_mismatch":
        return "value_mismatch"
    if status == "gold_non_numeric":
        return "gold_not_numeric"
    return "other"


# ---------------------------------------------------------------------------
# 官方 gold（exe_ans）加载
# ---------------------------------------------------------------------------
def load_exe_ans_map() -> Tuple[Dict[str, float], bool]:
    """从 FinQA dev.json 读取官方执行答案 exe_ans（id → float）。

    官方 evaluate.py 的 gold 是 qa.exe_ans（gold 程序执行结果，5 位小数），
    而非标注字符串 answer。文件缺失/解析失败 → ({}, False)，回退 answer_clean 口径。
    """
    try:
        cfg = load_config()
        p = project_path(cfg["data"]["finqa_dev"])
        dev = json.load(open(p, encoding="utf-8"))
        m: Dict[str, float] = {}
        for d in dev:
            v = (d.get("qa") or {}).get("exe_ans")
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                m[d["id"]] = float(v)
        return m, True
    except Exception:  # noqa: BLE001
        return {}, False


# ---------------------------------------------------------------------------
# 单样本评测
# ---------------------------------------------------------------------------
def eval_one(sample: Dict[str, Any], ds_cfg: Dict[str, str], qa_cfg: Dict[str, Any],
             ds_base_url: str, calc_client, exe_map: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """单样本完整链路：NL2Program → 白名单预检 → calc → EM。"""
    exe_map = exe_map or {}
    rec: Dict[str, Any] = {
        "id": sample["id"], "question": sample["question"][:300],
        "gold_raw": sample["answer_raw"], "gold": sample["answer_clean"],
        "gold_pct": sample["gold_pct"],
        "gold_exe_ans": exe_map.get(sample["id"]),   # 官方执行答案（新增，供口径对比）
        "status": "", "program": None,
        "pred": None, "unit": None, "message": "",
        "failure_reason": "", "llm_retries": 0,
    }
    # ---- a. NL2Program（指数退避重试在 llm_nl2program 内部） ----
    try:
        program, err = llm_nl2program(sample, ds_cfg, qa_cfg, ds_base_url)
    except Exception as exc:  # noqa: BLE001
        rec.update(status="llm_error", message=f"DeepSeek 调用失败: {type(exc).__name__}: {str(exc)[:150]}")
        rec["failure_reason"] = classify_failure(rec["status"], rec["message"])
        rec["llm_retries"] = sample.get("llm_retries", 0)
        return rec
    rec["llm_retries"] = sample.get("llm_retries", 0)
    if program is None:
        rec.update(status="llm_error", message=err or "程序为空")
        rec["failure_reason"] = classify_failure(rec["status"], rec["message"])
        return rec
    rec["program"] = program

    # ---- b. 白名单预检 ----
    verr = validate_program_client(program)
    if verr:
        rec.update(status="program_invalid", message=verr)
        rec["failure_reason"] = classify_failure(rec["status"], rec["message"])
        return rec

    # ---- c. calc 执行 ----
    body, status = run_calc(calc_client, program, sample["table_markdown"])
    rec["unit"] = body.get("unit")
    rec["pred"] = body.get("result")
    rec["message"] = body.get("message") or ""
    if status in ("schema_error", "semantic_error", "http_error"):
        rec.update(status=f"calc_{status}")
        rec["failure_reason"] = classify_failure(rec["status"], rec["message"])
        return rec

    # ---- d. EM ----
    if sample["answer_clean"] is None:
        rec.update(status="gold_non_numeric")
        rec["failure_reason"] = classify_failure(rec["status"], rec["message"])
        return rec
    ok = numeric_em(rec["pred"], sample["answer_clean"], sample["gold_pct"], rec["unit"] or "", qa_cfg)
    rec["official_exe"] = official_exe_acc(rec["pred"], sample["answer_clean"],
                                           sample["gold_pct"], rec["unit"] or "",
                                           exe_ans=exe_map.get(sample["id"]))
    rec.update(status="em_ok" if ok else "em_mismatch")
    rec["failure_reason"] = classify_failure(rec["status"], rec["message"])
    return rec


def _strict_official_ok(r: Dict[str, Any]) -> bool:
    """严格官方口径（参考）：raw pred 直接 round-5 比对 exe_ans（缺失回退 answer_clean），
    不做 % 缩放对齐。"""
    pred = r.get("pred")
    if not isinstance(pred, (int, float)) or isinstance(pred, bool):
        return False
    base = r.get("gold_exe_ans")
    if base is None:
        base = r.get("gold")
    if base is None:
        return False
    return round(float(pred), 5) == round(float(base), 5)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def _print_progress(done: int, total: int, t0: float, every: int) -> None:
    """进度行：完成数/总数、百分比、已用时间、ETA（flush=True 保证后台可见）。"""
    if total and (done % every == 0 or done == total):
        el = time.time() - t0
        rate = done / el if el > 0 else 0.0
        eta = (total - done) / rate if rate > 0 else 0.0
        print(f"  [eval_e2e] 进度 {done}/{total}（{done / total * 100:.1f}%）"
              f" 已用 {el:.0f}s ETA {eta:.0f}s", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="FinSight RAG 问答/计算评测（FinQA）")
    ap.add_argument("--limit", type=int, default=None, help="只评测前 N 条（默认全部 883）")
    ap.add_argument("--out", default=None, help="报告输出路径")
    ap.add_argument("--max-workers", type=int, default=None, help="并发数（默认取 config）")
    ap.add_argument("--max-tokens", type=int, default=None,
                    help=f"NL2Program 输出上限（默认 max(config, {DEFAULT_MAX_TOKENS})，防 JSON 截断）")
    ap.add_argument("--llm-retries", type=int, default=None,
                    help=f"DeepSeek 指数退避重试次数（默认 {DEFAULT_LLM_RETRIES}）")
    args = ap.parse_args()

    cfg = load_config()
    qa = cfg["qa_eval"]
    # max_tokens 抬升：config 中 600 过小导致程序 JSON 截断（历史 6 条 llm_error 均为截断）
    qa["deepseek_max_tokens"] = max(qa.get("deepseek_max_tokens", 0),
                                    args.max_tokens or DEFAULT_MAX_TOKENS)
    qa["llm_retries"] = args.llm_retries or qa.get("llm_retries", DEFAULT_LLM_RETRIES)
    max_workers = args.max_workers or qa.get("max_workers", 8)

    ds = json.load(open(out_path("datasets_dir", "finqa_set.json"), encoding="utf-8"))["data"]
    if args.limit:
        ds = ds[: args.limit]

    ds_cfg = get_deepseek_config()
    if not ds_cfg.get("key"):
        print("[eval_e2e] ⚠️ application.yml 未读到 deepseek.api.key，全部样本将记 llm_error 降级")
    # application.yml 中 deepseek.api.url 已含 /v1（如 https://api.deepseek.com/v1）
    ds_base_url = ds_cfg.get("url", "").rstrip("/")

    # 官方 gold（exe_ans）：官方 ExeAcc 口径的比对基准
    exe_map, exe_ok = load_exe_ans_map()
    if not exe_ok:
        print("[eval_e2e] ⚠️ 未能读取 FinQA dev.json 的 exe_ans，官方 ExeAcc 回退 answer_clean 口径")

    calc_client = get_parse_client()
    print(f"[eval_e2e] 启动：{len(ds)} 条，workers={max_workers}，max_tokens={qa['deepseek_max_tokens']}，"
          f"llm_retries={qa['llm_retries']}，exe_ans={'启用' if exe_ok else '回退'}",
          flush=True)
    records: List[Dict[str, Any]] = []
    t0 = time.time()
    every = max(1, len(ds) // 100) if ds else 1
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(eval_one, s, ds_cfg, qa, ds_base_url, calc_client, exe_map): s for s in ds}
        done = 0
        for fut in as_completed(futures):
            records.append(fut.result())
            done += 1
            _print_progress(done, len(ds), t0, every)
    calc_client.close()
    records.sort(key=lambda r: r["id"])

    # ---- 汇总 ----
    total = len(records)
    cnt: Dict[str, int] = {}
    detail: Dict[str, Dict[str, int]] = {}
    for r in records:
        st = r["status"]
        cnt[st] = cnt.get(st, 0) + 1
        reason = r.get("failure_reason") or "ok"
        detail.setdefault(st, {})
        detail[st][reason] = detail[st].get(reason, 0) + 1
    em_ok = cnt.get("em_ok", 0)
    off_exe_ok = sum(1 for r in records if r.get("official_exe"))
    # 严格口径参考：不做 % 缩放对齐（raw pred 直接 round-5 比 exe_ans/answer_clean）
    off_exe_strict = sum(1 for r in records if _strict_official_ok(r))
    attempted = total - cnt.get("llm_error", 0) - cnt.get("program_parse_error", 0) \
        - cnt.get("program_invalid", 0)
    exec_ok = attempted - cnt.get("calc_schema_error", 0) - cnt.get("calc_semantic_error", 0) \
        - cnt.get("calc_http_error", 0)
    summary = {
        "total": total,
        "em_count": em_ok,
        "em_rate": em_ok / total if total else None,
        "official_exe_count": off_exe_ok,
        "official_exe_rate": off_exe_ok / total if total else None,
        "official_exe_rate_strict": off_exe_strict / total if total else None,
        "attempted": attempted,
        "exec_ok": exec_ok,
        "exec_rate": exec_ok / attempted if attempted else None,
        "failure_breakdown": cnt,
        "failure_breakdown_detail": detail,
    }
    report = {
        "meta": {
            "module": "qa", "generated_at": timestamp_str(),
            "params": {"deepseek_model": ds_cfg.get("model"), "deepseek_base_url": ds_base_url,
                       "few_shot": len(_FEWSHOT_EXAMPLES), "temperature": qa["deepseek_temperature"],
                       "max_tokens": qa["deepseek_max_tokens"], "llm_retries": qa["llm_retries"],
                       "max_workers": max_workers,
                       "em_rel_tol": qa["em_rel_tol"], "em_abs_tol": qa["em_abs_tol"],
                       "exe_ans_enabled": exe_ok},
            "note": "EM 分母=全体样本；执行成功率=可执行样本（合法程序并调用 calc）中执行成功占比；"
                    "official_exe_rate=官方 FinQA 执行精度（round-5 精确相等，gold 取 dev.json 的 "
                    "qa.exe_ans，缺失时回退 answer_clean）分母=全体样本；"
                    "official_exe_rate_strict=不做 % 缩放对齐的严格参考口径；"
                    "% 答案 gold 已 ÷100（prepare_datasets 清洗），pred 做 raw/÷100/×100 缩放对齐取匹配者；"
                    "DeepSeek key 读取自 application.yml deepseek.api.key，重试次数见 llm_retries，"
                    "max_tokens 已抬升至 >=3000 防程序 JSON 截断。",
        },
        "summary": summary,
        "per_sample": records,
    }
    out = Path(args.out) if args.out else out_path("qa_dir", f"report-{timestamp_str()}.json")
    write_json_report(out, report)

    # ---- 控制台摘要 ----
    print(f"[eval_e2e] 完成：{total} 条，耗时 {time.time() - t0:.0f}s")
    print(f"  数值 EM：{summary['em_rate']:.2%}（{em_ok}/{total}，分母=全体样本）")
    print(f"  官方ExeAcc(round-5, exe_ans)：{summary['official_exe_rate']:.2%}（{off_exe_ok}/{total}）"
          f"  [严格口径 {summary['official_exe_rate_strict']:.2%}]")
    print(f"  执行成功率：{summary['exec_rate']:.2%}（{exec_ok}/{attempted}，可执行样本）")
    print("  失败分类：")
    for k in sorted(cnt, key=lambda x: -cnt[x]):
        print(f"    {k}: {cnt[k]}")
        if k in detail and len(detail[k]) > 1:
            for reason, n in sorted(detail[k].items(), key=lambda x: -x[1]):
                print(f"      └ {reason}: {n}")
    print(f"  报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
