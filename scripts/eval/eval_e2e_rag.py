# -*- coding: utf-8 -*-
"""FinSight RAG M4 评测 —— 端到端 RAG 评测（eval_e2e_rag.py）

链路（对 FinQA dev 883 条）：
    a. 检索：问题文本 → 后端混合检索 GET /api/v1/search/hybrid
       （rerankEnabled/ topK / index 可配，指数退避重试 ≥3 次）；
    b. 组装：检索 chunk → 表格型 chunk（blockType=table 且 tableMarkdown 非空）清洗为
       calc 引擎可用 markdown 表（t1..tn）；文本型 chunk 组装为段落；规则见
       clean_table_md / assemble_context（可配置：--top-k 控制检索条数）；
    c. 计算：NL2Program（DeepSeek，指数退避重试 ≥3 次）→ 白名单预检 →
       8801 /calc（多表）→ 数值 EM；
    d. 对照：同一问题用数据集自带 gold table_markdown 跑同一条链路（gold_EM）；
    e. 记录：检索命中（前 5 条 chunk 内任一 chunk 含 gold 表格关键数值
       或 指标名+年份，复用 eval_retrieval.is_hit 思路）、
       context_gap = gold_EM - retrieved_EM。

与 eval_e2e 的唯一区别：retrieved 链路的 table_markdown 来自**检索结果**而非数据集；
gold 链路完全复用 eval_e2e 的 prompt/预检/calc/EM 口径。

指标（报告两层）：
    第一层：检索命中率 R@5 —— 关键现实约束：本库语料为 64 份年报（34 中文 + 20 英文
        10-K），FinQA 问题覆盖 S&P 公司年报，语料覆盖度极低，命中率很可能很低；
        这是诚实的端到端评估起点（见报告 note）。
    第二层：gold_EM（同计算链路上限对照）/ retrieved_EM / context_gap /
        按命中/未命中分组的 retrieved_EM。

用法：
    python eval_e2e_rag.py [--limit N] [--max-workers 8] [--index knowledge_base]
                           [--top-k 5] [--rerank true] [--out PATH] [--selftest]
输出：docs/eval/qa/rag-<时间戳>.json（汇总 + 逐样本明细，每条含 id 便于失败补跑）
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

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (get_backend_client, get_deepseek_config, get_parse_client,
                    load_config, md_table_to_rows, out_path, timestamp_str,
                    write_json_report)
from eval_e2e import (SYSTEM_PROMPT, build_user_prompt, extract_program_json,
                      numeric_em, official_exe_acc, validate_program_client)
from eval_retrieval import extract_gold, is_hit  # noqa: E402

RETRIES = 3          # DeepSeek / 后端检索重试次数（指数退避 2^attempt 秒）
PROGRESS_EVERY = 10  # 进度条刷新间隔（条）

# 语料覆盖说明（报告 note 固定文案，随参数动态补充）
_NOTE = (
    "端到端 RAG 评测：检索上下文（后端混合检索 topK 条）→ NL2Program → calc → EM。"
    "检索命中判定 = 前 5 条 chunk 内任一 chunk 含 gold 表格关键数值（|v|>=1 且非 1/100，"
    "1e-6 相对容差）或 指标名+年份（复用 eval_retrieval.is_hit）。"
    "关键现实约束：本库语料为 64 份年报（34 中文 + 20 英文 10-K），FinQA 问题覆盖 S&P "
    "公司年报，语料覆盖度极低 → 检索命中率预计很低，retrieved_EM 主要受限于检索而非计算；"
    "检索上下文无可用表格时记 no_table_context（EM=0，不调用 LLM，节省额度）。"
    "因此本报告以『检索命中率』为第一层指标；gold_EM 为同计算链路上限对照；"
    "context_gap = gold_EM - retrieved_EM 量化检索引入的端到端损失。"
)


# ---------------------------------------------------------------------------
# 检索（带指数退避重试）
# ---------------------------------------------------------------------------
def search_once_retry(client, query: str, top_k: int, rerank: bool, index: str,
                      retries: int = RETRIES) -> List[Dict[str, Any]]:
    """单次混合检索（指数退避重试；全部失败返回 []，由空结果/命中率暴露）。"""
    last_err = ""
    for attempt in range(retries):
        try:
            resp = client.get("/api/v1/search/hybrid", params={
                "query": query, "topK": top_k,
                "rerankEnabled": "true" if rerank else "false", "index": index})
            resp.raise_for_status()
            data = resp.json().get("data") or []
            return data if isinstance(data, list) else []
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {str(exc)[:120]}"
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    return []


# ---------------------------------------------------------------------------
# 检索 chunk → 组装上下文
# ---------------------------------------------------------------------------
def clean_table_md(md: str, min_header_cells: int = 2) -> Optional[str]:
    """清洗 PDF 解析出的表格 markdown → calc 引擎可用格式；不可用返回 None。

    规则（PDF 解析表格常见问题）：
      1. 只取 | 开头行，丢弃分隔行（|---|）；
      2. 合并 '$' 独立单元格（`| $ | 1,940.7 |` → `| $1,940.7 |`，避免错位）；
      3. 删全空列（所有行该位置都为空），等宽补齐；
      4. 取首个非空单元格数 >= min_header_cells 的行作表头，其上行（标题/分类行）丢弃；
      5. 单元格去 '$'（calc 引擎不识别货币符号）；
      6. 表头非空单元格不足 / 无数据行（第一列非空）→ None（该表不可用于 calc）。
    """
    lines = [ln for ln in md.splitlines() if ln.strip().startswith("|")]
    if not lines:
        return None
    grid: List[List[str]] = []
    for ln in lines:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue  # 分隔行
        grid.append(cells)
    if not grid:
        return None
    # 合并 '$' 独立单元格
    merged: List[List[str]] = []
    for row in grid:
        out: List[str] = []
        i = 0
        while i < len(row):
            if row[i] == "$" and i + 1 < len(row):
                out.append("$" + row[i + 1])
                i += 2
            else:
                out.append(row[i])
                i += 1
        merged.append(out)
    grid = merged
    # 等宽 + 删全空列
    ncols = max(len(r) for r in grid)
    grid = [r + [""] * (ncols - len(r)) for r in grid]
    keep = [c for c in range(ncols) if any(r[c] for r in grid)]
    grid = [[r[c] for c in keep] for r in grid]
    # 找表头行（首个非空单元格 >= min_header_cells 的行）
    hi = next((i for i, r in enumerate(grid)
               if sum(1 for c in r if c.strip()) >= min_header_cells), None)
    if hi is None:
        return None
    header = grid[hi]
    data = [r for r in grid[hi + 1:] if r and r[0].strip()]
    if not data:
        return None
    # 等宽渲染（单元格去 $）
    ncols = max(len(header), max(len(r) for r in data))

    def fmt_row(row: List[str]) -> str:
        cells = [c.replace("$", "").strip() for c in row] + [""] * (ncols - len(row))
        return "| " + " | ".join(cells) + " |"

    out_lines = [fmt_row(header), "|" + "|".join(["---"] * ncols) + "|"]
    out_lines += [fmt_row(r) for r in data]
    return "\n".join(out_lines)


def assemble_context(chunks: List[Dict[str, Any]], max_tables: int = 4,
                     max_paragraphs: int = 10) -> Dict[str, Any]:
    """检索 chunks → 组装上下文：{tables, paragraphs, context_text, n_tables, ...}。

    表格型 chunk（blockType=table 且 tableMarkdown 非空）：clean_table_md 清洗，
      可用则入 tables（命名为 t1..tn），不可用降级为段落；文本型 chunk → 段落。
    上下文文本 = 表格（按序）+ 段落，供审计与 selftest 展示。
    """
    tables: List[Dict[str, Any]] = []
    paragraphs: List[str] = []
    table_chunks = 0
    for c in chunks:
        md = c.get("tableMarkdown")
        if md and c.get("blockType") == "table":
            table_chunks += 1
            cleaned = clean_table_md(md)
            if cleaned:
                tables.append({"md": cleaned, "chunk": c})
            else:
                t = (c.get("textContent") or "").strip()
                if t:
                    paragraphs.append(t)
        else:
            t = (c.get("textContent") or "").strip()
            if t:
                paragraphs.append(t)
    tables = tables[:max_tables]
    tables_info: Dict[str, Dict[str, Any]] = {}
    for i, t in enumerate(tables, 1):
        rows = md_table_to_rows(t["md"])
        header = rows[0] if rows else []
        cols = [c for c in header if c.strip()]
        row_names = [r[0].strip() for r in rows[1:] if r and r[0].strip()]
        tables_info[f"t{i}"] = {"md": t["md"], "columns": cols,
                                "row_names": row_names[:60], "chunk": t["chunk"]}
    parts: List[str] = []
    for name, info in tables_info.items():
        parts.append(f"## 表格 {name}\n{info['md']}")
    for i, p in enumerate(paragraphs[:max_paragraphs], 1):
        parts.append(f"## 文本片段 {i}\n{p}")
    return {"tables": tables_info, "paragraphs": paragraphs[:max_paragraphs],
            "context_text": "\n\n".join(parts), "n_tables": len(tables_info),
            "n_paragraphs": min(len(paragraphs), max_paragraphs),
            "table_chunks": table_chunks,
            "degraded_tables": max(0, table_chunks - len(tables_info))}


def build_user_prompt_ctx(sample: Dict[str, Any], tables_info: Dict[str, Any]) -> str:
    """检索版用户提示：问题 + 各表列/实体（列/实体从清洗后表格提取，供 LLM 精确引用）。"""
    parts = [f"问题：{sample['question']}", "", "可用表格："]
    for name, info in tables_info.items():
        cols = " | ".join(info["columns"])
        rows = ", ".join(info["row_names"][:40])
        parts.append(f"- 表名: {name}; 列: {cols}; 实体（第一列取值）: {rows}")
    parts += ["", "请生成计算程序（JSON 数组）："]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# LLM NL2Program（指数退避重试）与 calc 执行（多表）
# ---------------------------------------------------------------------------
def llm_nl2program_retry(user_prompt: str, ds_cfg: Dict[str, str], qa_cfg: Dict[str, Any],
                         ds_base_url: str, retries: int = RETRIES) -> Tuple[Any, str]:
    """调 DeepSeek 生成程序（指数退避重试 retries 次）。返回 (program 或 None, err 或 "")。"""
    payload = {
        "model": ds_cfg["model"],
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": qa_cfg["deepseek_temperature"],
        "max_tokens": qa_cfg["deepseek_max_tokens"],
    }
    last_err = ""
    for attempt in range(retries):
        try:
            resp = httpx.post(ds_base_url + "/chat/completions",
                              headers={"Authorization": f"Bearer {ds_cfg['key']}"},
                              json=payload, timeout=120)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return extract_program_json(content), ""
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {str(exc)[:150]}"
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    return None, last_err


def run_calc_multi(client, program: Any, tables: Dict[str, str]) -> Tuple[Dict[str, Any], str]:
    """调 8801 /calc（多表）。返回 (响应, 状态)；状态 ∈ success/schema_error/semantic_error/http_error。"""
    try:
        resp = client.post("/calc", json={"program": program, "tables": tables}, timeout=60)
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


# ---------------------------------------------------------------------------
# 单样本两条链路
# ---------------------------------------------------------------------------
def eval_core(sample: Dict[str, Any], ds_cfg: Dict[str, str], qa_cfg: Dict[str, Any],
              ds_base_url: str, calc_client, user_prompt: str,
              tables: Dict[str, str]) -> Dict[str, Any]:
    """给定 prompt 与表格集：NL2Program → 白名单预检 → calc（多表）→ EM。"""
    rec: Dict[str, Any] = {
        "id": sample["id"], "question": sample["question"][:300],
        "gold_raw": sample["answer_raw"], "gold": sample["answer_clean"],
        "gold_pct": sample["gold_pct"], "status": "", "program": None,
        "pred": None, "unit": None, "message": "", "official_exe": False,
    }
    program, err = llm_nl2program_retry(user_prompt, ds_cfg, qa_cfg, ds_base_url)
    if program is None:
        rec.update(status="llm_error", message=err or "程序为空")
        return rec
    rec["program"] = program
    verr = validate_program_client(program)
    if verr:
        rec.update(status="program_invalid", message=verr)
        return rec
    body, status = run_calc_multi(calc_client, program, tables)
    rec["unit"] = body.get("unit")
    rec["pred"] = body.get("result")
    rec["message"] = body.get("message") or ""
    if status == "schema_error":
        rec.update(status="calc_schema_error")
        return rec
    if status == "semantic_error":
        rec.update(status="calc_semantic_error")
        return rec
    if status == "http_error":
        rec.update(status="calc_http_error")
        return rec
    if sample["answer_clean"] is None:
        rec.update(status="gold_non_numeric")
        return rec
    ok = numeric_em(rec["pred"], sample["answer_clean"], sample["gold_pct"], rec["unit"] or "", qa_cfg)
    rec["official_exe"] = official_exe_acc(rec["pred"], sample["answer_clean"],
                                           sample["gold_pct"], rec["unit"] or "")
    rec.update(status="em_ok" if ok else "em_mismatch")
    return rec


def eval_one_gold(sample: Dict[str, Any], ds_cfg: Dict[str, str], qa_cfg: Dict[str, Any],
                  ds_base_url: str, calc_client) -> Dict[str, Any]:
    """gold 上下文链路（与 eval_e2e.eval_one 同口径）：数据集自带 table_markdown → t1。"""
    return eval_core(sample, ds_cfg, qa_cfg, ds_base_url, calc_client,
                     build_user_prompt(sample), {"t1": sample["table_markdown"]})


def eval_one_retrieved(sample: Dict[str, Any], ds_cfg: Dict[str, str], qa_cfg: Dict[str, Any],
                       ds_base_url: str, calc_client, ctx: Dict[str, Any]) -> Dict[str, Any]:
    """检索上下文链路：组装上下文 → NL2Program → calc（多表 t1..tn）→ EM。

    无可用表格时记 no_table_context（EM=0，不调用 LLM）。
    """
    if not ctx["tables"]:
        return {"id": sample["id"], "question": sample["question"][:300],
                "gold_raw": sample["answer_raw"], "gold": sample["answer_clean"],
                "gold_pct": sample["gold_pct"], "status": "no_table_context",
                "program": None, "pred": None, "unit": None,
                "message": "检索上下文无可用表格（全部降级为段落/空），跳过 LLM/calc",
                "official_exe": False}
    tables = {name: info["md"] for name, info in ctx["tables"].items()}
    user_prompt = build_user_prompt_ctx(sample, ctx["tables"])
    return eval_core(sample, ds_cfg, qa_cfg, ds_base_url, calc_client, user_prompt, tables)


def check_hit(chunks: List[Dict[str, Any]], gold: Dict[str, Any], k: int = 5) -> Dict[str, Any]:
    """前 k 条 chunk 内是否命中 gold（数值 或 指标名+年份）。返回 {hit, hit_way, first_hit_rank}。"""
    for rank, c in enumerate(chunks[:k], 1):
        ok, way = is_hit(c, gold)
        if ok:
            return {"hit": True, "hit_way": way, "first_hit_rank": rank}
    return {"hit": False, "hit_way": None, "first_hit_rank": None}


def run_one(sample: Dict[str, Any], client, calc_client, ds_cfg: Dict[str, str],
            qa_cfg: Dict[str, Any], ds_base_url: str, args) -> Dict[str, Any]:
    """单样本：检索 → 命中 → 组装 → gold 链路 + retrieved 链路 → EM/context_gap。"""
    rec: Dict[str, Any] = {
        "id": sample["id"], "filename": sample.get("filename"),
        "question": sample["question"][:300],
        "gold_raw": sample["answer_raw"], "gold": sample["answer_clean"],
        "gold_pct": sample["gold_pct"],
        "gold_status": None, "retrieved_status": None,
        "gold_em": False, "retrieved_em": False,
        "hit": False, "hit_way": None, "first_hit_rank": None,
        "n_chunks": 0, "table_chunks": 0, "n_tables": 0, "degraded_tables": 0,
        "n_paragraphs": 0, "context_gap": None,
        "gold_pred": None, "retrieved_pred": None, "retrieved_message": "",
        "retrieved_program": None, "error": None,
    }
    try:
        gold = extract_gold({"ground_truth": sample["table_markdown"]})
        chunks = search_once_retry(client, sample["question"], args.top_k, args.rerank, args.index)
        rec["n_chunks"] = len(chunks)
        rec.update(check_hit(chunks, gold))
        ctx = assemble_context(chunks)
        rec["table_chunks"] = ctx["table_chunks"]
        rec["n_tables"] = ctx["n_tables"]
        rec["degraded_tables"] = ctx["degraded_tables"]
        rec["n_paragraphs"] = ctx["n_paragraphs"]
        grec = eval_one_gold(sample, ds_cfg, qa_cfg, ds_base_url, calc_client)
        rrec = eval_one_retrieved(sample, ds_cfg, qa_cfg, ds_base_url, calc_client, ctx)
        rec["gold_status"] = grec["status"]
        rec["retrieved_status"] = rrec["status"]
        rec["gold_em"] = grec["status"] == "em_ok"
        rec["retrieved_em"] = rrec["status"] == "em_ok"
        rec["gold_pred"] = grec.get("pred")
        rec["retrieved_pred"] = rrec.get("pred")
        rec["retrieved_message"] = (rrec.get("message") or "")[:200]
        rec["retrieved_program"] = rrec.get("program")
        rec["context_gap"] = int(rec["gold_em"]) - int(rec["retrieved_em"])
    except Exception as exc:  # noqa: BLE001 单条失败不拖垮整批
        rec["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"
    return rec


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
def aggregate(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """汇总：gold_EM / retrieved_EM / R@5 命中率 / context_gap / 按命中分组 / 失败分类。"""
    n = len(records)

    def rate(cond, pool=None):
        pool = records if pool is None else pool
        return (sum(1 for r in pool if cond(r)) / len(pool)) if pool else None

    gold_em = rate(lambda r: r["gold_em"])
    retr_em = rate(lambda r: r["retrieved_em"])
    hit = rate(lambda r: r["hit"])
    hit_pool = [r for r in records if r["hit"]]
    miss_pool = [r for r in records if not r["hit"]]
    gaps = [r["context_gap"] for r in records if r["context_gap"] is not None]
    no_ctx = [r for r in records if r["retrieved_status"] == "no_table_context"]
    fbd: Dict[str, int] = {}
    for r in records:
        fbd[r["retrieved_status"] or "?"] = fbd.get(r["retrieved_status"] or "?", 0) + 1
    gbd: Dict[str, int] = {}
    for r in records:
        gbd[r["gold_status"] or "?"] = gbd.get(r["gold_status"] or "?", 0) + 1
    return {
        "n": n,
        "gold_em": gold_em, "gold_em_count": sum(1 for r in records if r["gold_em"]),
        "retrieved_em": retr_em, "retrieved_em_count": sum(1 for r in records if r["retrieved_em"]),
        "hit_rate_r5": hit, "hit_count": sum(1 for r in records if r["hit"]),
        "context_gap": (gold_em - retr_em) if gold_em is not None and retr_em is not None else None,
        "context_gap_mean": (sum(gaps) / len(gaps)) if gaps else None,
        "retrieved_em_by_hit": {
            "hit": rate(lambda r: r["retrieved_em"], hit_pool),
            "miss": rate(lambda r: r["retrieved_em"], miss_pool),
            "n_hit": len(hit_pool), "n_miss": len(miss_pool)},
        "no_table_context_ratio": len(no_ctx) / n if n else None,
        "no_table_context_count": len(no_ctx),
        "degraded_table_ratio": sum(1 for r in records if r.get("degraded_tables")) / n if n else None,
        "retrieved_failure_breakdown": fbd,
        "gold_failure_breakdown": gbd,
    }


# ---------------------------------------------------------------------------
# selftest：前 3 条完整中间过程
# ---------------------------------------------------------------------------
def run_selftest(ds, client, calc_client, ds_cfg, qa_cfg, ds_base_url, args,
                 rerank: bool) -> int:
    print(f"[selftest] 跑前 {len(ds)} 条，打印完整中间过程（含少量 DeepSeek 调用）", flush=True)
    for s in ds:
        print(f"\n{'=' * 70}\n样本 {s['id']} | {s['filename']}", flush=True)
        print(f"问题: {s['question']}", flush=True)
        print(f"gold 答案: {s['answer_raw']!r} (clean={s['answer_clean']}, pct={s['gold_pct']})", flush=True)

        # ---- a. 检索 ----
        print(f"\n[a. 检索] GET /api/v1/search/hybrid query={s['question'][:80]!r} "
              f"topK={args.top_k} rerankEnabled={rerank} index={args.index}", flush=True)
        chunks = search_once_retry(client, s["question"], args.top_k, rerank, args.index)
        print(f"返回 {len(chunks)} 条 chunk:", flush=True)
        for i, c in enumerate(chunks, 1):
            bt = c.get("blockType")
            tc = (c.get("textContent") or "")[:130].replace("\n", " ")
            md = c.get("tableMarkdown")
            print(f"  chunk[{i}] blockType={bt} score={c.get('score')} "
                  f"rerank={c.get('rerankScore')} | 文本={tc!r} | tableMarkdown={'有' if md else '无'}", flush=True)

        # ---- b. 命中与组装 ----
        gold = extract_gold({"ground_truth": s["table_markdown"]})
        hit = check_hit(chunks, gold)
        print(f"\n[b. 命中] {hit}（gold 数值键 {len(gold['values'])} 个, 指标名 {len(gold['names'])} 个, "
              f"年份 {gold['years']}）", flush=True)
        ctx = assemble_context(chunks)
        print(f"[b. 组装] 表格型 chunk {ctx['table_chunks']} 个 → 可用表 {ctx['n_tables']} 张 "
              f"(降级 {ctx['degraded_tables']}), 段落 {ctx['n_paragraphs']} 段", flush=True)
        for name, info in ctx["tables"].items():
            print(f"  {name}: 列={info['columns']}", flush=True)
            print(f"      实体={info['row_names'][:8]}", flush=True)
            print(f"      md={info['md'][:260]!r}", flush=True)
        if ctx["context_text"]:
            print(f"[b. 上下文文本(前 400 字符)]\n{ctx['context_text'][:400]}", flush=True)

        # ---- c. gold 链路 ----
        print(f"\n[c. gold 链路] 数据集自带 table_markdown → NL2Program → calc", flush=True)
        grec = eval_one_gold(s, ds_cfg, qa_cfg, ds_base_url, calc_client)
        print(f"  program={json.dumps(grec.get('program'), ensure_ascii=False)[:400]}", flush=True)
        print(f"  pred={grec.get('pred')} unit={grec.get('unit')} status={grec.get('status')} "
              f"EM={grec['status'] == 'em_ok'} msg={grec.get('message', '')[:80]}", flush=True)

        # ---- d. retrieved 链路 ----
        print(f"\n[d. retrieved 链路] 检索上下文 → NL2Program → calc", flush=True)
        rrec = eval_one_retrieved(s, ds_cfg, qa_cfg, ds_base_url, calc_client, ctx)
        print(f"  program={json.dumps(rrec.get('program'), ensure_ascii=False)[:400]}", flush=True)
        print(f"  pred={rrec.get('pred')} unit={rrec.get('unit')} status={rrec.get('status')} "
              f"EM={rrec['status'] == 'em_ok'} msg={rrec.get('message', '')[:80]}", flush=True)
        print(f"  context_gap = {int(grec['status'] == 'em_ok') - int(rrec['status'] == 'em_ok')}", flush=True)
    print(f"\n[selftest] 完成", flush=True)
    return 0


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def _fix_console_encoding() -> None:
    """Windows GBK 终端兜底：stdout/stderr 改 UTF-8 + errors=replace，避免非 GBK 字符崩溃。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 非 TextIOWrapper 等场景忽略
            pass


def main() -> int:
    _fix_console_encoding()
    ap = argparse.ArgumentParser(
        description="FinSight RAG 端到端 RAG 评测（真实检索上下文 → NL2Program → calc → EM）")
    ap.add_argument("--limit", type=int, default=0, help="只评测前 N 条（0=全部 883）")
    ap.add_argument("--max-workers", type=int, default=8, help="并发数（默认 8）")
    ap.add_argument("--index", default="knowledge_base",
                    help="检索索引（knowledge_base=v4 基线 / knowledge_base_qwen3=本地 Qwen3）")
    ap.add_argument("--top-k", type=int, default=5, help="检索 topK（默认 5，R@5 口径）")
    ap.add_argument("--rerank", default="true", choices=["true", "false"],
                    help="是否启用 rerank（默认 true）")
    ap.add_argument("--out", default=None, help="报告输出路径（默认 docs/eval/qa/rag-<ts>.json）")
    ap.add_argument("--selftest", action="store_true",
                    help="冒烟：只跑前 3 条并打印完整中间过程（允许少量 DeepSeek 调用）")
    args = ap.parse_args()

    cfg = load_config()
    qa = cfg["qa_eval"]
    ds = json.load(open(out_path("datasets_dir", "finqa_set.json"), encoding="utf-8"))["data"]
    if args.limit and args.limit > 0:
        ds = ds[: args.limit]

    ds_cfg = get_deepseek_config()
    if not ds_cfg.get("key"):
        print("[eval_e2e_rag] ⚠️ application.yml 未读到 deepseek.api.key，LLM 调用将全部失败", flush=True)
    ds_base_url = ds_cfg.get("url", "").rstrip("/")
    rerank = args.rerank == "true"

    client, _token = get_backend_client(with_auth=True)
    calc_client = get_parse_client()

    if args.selftest:
        rc = run_selftest(ds[:3], client, calc_client, ds_cfg, qa, ds_base_url, args, rerank)
        client.close()
        calc_client.close()
        return rc

    print(f"[eval_e2e_rag] 样本 {len(ds)} 条，并发 {args.max_workers}，index={args.index}，"
          f"topK={args.top_k}，rerank={rerank}，DeepSeek model={ds_cfg.get('model')}", flush=True)
    t0 = time.time()
    results: List[Dict[str, Any]] = []
    done = 0
    with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
        futures = {ex.submit(run_one, s, client, calc_client, ds_cfg, qa, ds_base_url, args): s
                   for s in ds}
        for fut in as_completed(futures):
            r = fut.result()
            if r is not None:
                results.append(r)
            done += 1
            if done % PROGRESS_EVERY == 0 or done == len(ds):
                el = time.time() - t0
                rate = done / el if el > 0 else 0.0
                eta = (len(ds) - done) / rate if rate > 0 else 0.0
                print(f"[进度 {done}/{len(ds)} ({done / len(ds) * 100:.0f}%) "
                      f"用时 {el / 60:.1f}min 预计剩余 {eta / 60:.1f}min]", flush=True)
    client.close()
    calc_client.close()
    results.sort(key=lambda r: r["id"])

    summary = aggregate(results)
    report = {
        "meta": {
            "module": "e2e-rag", "generated_at": timestamp_str(),
            "params": {"index": args.index, "top_k": args.top_k, "rerank": rerank,
                       "max_workers": args.max_workers,
                       "limit": args.limit or len(ds),
                       "deepseek_model": ds_cfg.get("model"),
                       "deepseek_base_url": ds_base_url,
                       "em_rel_tol": qa["em_rel_tol"], "em_abs_tol": qa["em_abs_tol"],
                       "retries": RETRIES},
            "note": _NOTE,
        },
        "summary": summary,
        "per_sample": results,
    }
    out = Path(args.out) if args.out else out_path("qa_dir", f"rag-{timestamp_str()}.json")
    write_json_report(out, report)

    print("\n=== 端到端 RAG 评测汇总 ===", flush=True)
    print(f"  样本数: {summary['n']}", flush=True)
    print(f"  [第一层指标] 检索命中率 R@5: {summary['hit_rate_r5']:.2%} "
          f"({summary['hit_count']}/{summary['n']})", flush=True)
    print(f"  gold_EM（数据集表格上限对照）: {summary['gold_em']:.2%} "
          f"({summary['gold_em_count']}/{summary['n']})", flush=True)
    print(f"  retrieved_EM（检索上下文）: {summary['retrieved_em']:.2%} "
          f"({summary['retrieved_em_count']}/{summary['n']})", flush=True)
    print(f"  context_gap: {summary['context_gap']:+.2%}", flush=True)
    rbh = summary["retrieved_em_by_hit"]
    print(f"  retrieved_EM 按命中分组: 命中组 {rbh['hit']:.2%} (n={rbh['n_hit']}) / "
          f"未命中组 {rbh['miss']:.2%} (n={rbh['n_miss']})", flush=True)
    print(f"  无可用表格(no_table_context): {summary['no_table_context_ratio']:.2%} "
          f"({summary['no_table_context_count']})", flush=True)
    print(f"  报告: {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
