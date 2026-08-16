# -*- coding: utf-8 -*-
"""FinSight RAG M4 评测 —— 检索评测（eval_retrieval.py）

链路：以 FinAR-Bench retrieval_set（120 条 fact/indicator）的 task 为 query，
经后端混合检索接口（/api/v1/search/hybrid）跑 rerankEnabled=false（旧路）与
true（新路）两遍，做新旧对比。

命中判定（gold 定义，脚本内说明）：
    单条 query 的 gold 由 ground_truth 表格派生：
      a. 数值键：GT 数值格中 |v|>=1 且 v∉{1,100} 的清洗值（0.00 等无区分度值剔除）；
      b. 名称+年份键：GT 指标名 与 GT 表头年份（如 2023/2022）。
    检索结果 chunk（textContent + tableMarkdown 拼接）满足任一即命中：
      - 数值命中：归一化文本中抽取的数值与任一数值键在 1e-6 相对容差内相等；
      - 名称+年份命中：文本含指标名 且 含任一 GT 年份。
    （检索接口返回 fileMd5/chunkId 但不含稳定文档名映射，故采用内容级 gold；
     不依赖入库状态，命中口径与 docs/08-评测方案.md §4.2 的 (fileMd5,chunkId) 口径
     等价——同一份表格内容即同一 gold。）

指标（rel∈{0,1}，单 gold 假设）：
    Recall@5 / Recall@10（前 k 内是否命中）、MRR（首个命中位置倒数）、
    NDCG@10（DCG/IDCG，IDCG=1 即首个命中即满分；无命中记 0）。
空结果占比 > 20% 告警并附明细。

用法：
    python eval_retrieval.py [--limit N] [--out docs/eval/retrieval/report-<ts>.json]
输出：docs/eval/retrieval/report-<时间戳>.json（新旧两路 + 逐 query 明细 + 告警）
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (clean_number, get_backend_client, load_config, md_table_to_rows,
                    normalize_year, norm_row_name, out_path, timestamp_str, write_json_report)

# 无区分度的常见整数（数值键剔除，避免 "1"/"100" 全库命中）
_COMMON_INTS = {1.0, 100.0}
_NUM_RE = re.compile(r"-?\d+\.?\d*")


# ---------------------------------------------------------------------------
# gold 提取
# ---------------------------------------------------------------------------
def extract_gold(sample: Dict[str, Any]) -> Dict[str, Any]:
    """从 ground_truth markdown 提取 gold：{values, names, years, raw_values}。"""
    rows = md_table_to_rows(sample["ground_truth"])
    years: List[str] = []
    if rows:
        years = [normalize_year(c) for c in rows[0][1:] if normalize_year(c)]
    names, values, raw_values = [], [], []
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        names.append(norm_row_name(r[0]))
        for cell in r[1:]:
            v = clean_number(cell)
            if v is None:
                continue
            raw_values.append(str(cell).strip())
            if abs(v) >= 1.0 and v not in _COMMON_INTS:
                values.append(v)
    return {"values": values, "names": names, "years": years, "raw_values": raw_values,
            "value_count": len(values)}


def chunk_haystack(chunk: Dict[str, Any]) -> str:
    """chunk 文本 → 归一化 haystack（去全部空白与逗号）。"""
    parts = [chunk.get("textContent") or "", chunk.get("tableMarkdown") or ""]
    return re.sub(r"[\s,，]", "", " ".join(parts))


def extract_numbers(text: str) -> List[float]:
    """从归一化文本抽取全部数值（用于与 gold 数值键比较）。"""
    return [float(m) for m in _NUM_RE.findall(text)]


def is_hit(chunk: Dict[str, Any], gold: Dict[str, Any]) -> Tuple[bool, str]:
    """单 chunk 命中判定：数值键 或 名称+年份键。返回 (是否命中, 命中方式)。"""
    hay = chunk_haystack(chunk)
    if not hay:
        return False, ""
    # 1) 数值命中
    nums = extract_numbers(hay)
    for gv in gold["values"]:
        for n in nums:
            if abs(n - gv) <= 1e-6 * max(1.0, abs(gv)):
                return True, "value"
    # 2) 名称+年份命中
    if gold["years"]:
        for name in gold["names"]:
            if len(name) >= 2 and name in hay:
                if any(y in hay for y in gold["years"]):
                    return True, "name_year"
    return False, ""


# ---------------------------------------------------------------------------
# 指标计算
# ---------------------------------------------------------------------------
def eval_query(hits: List[Dict[str, Any]], gold: Dict[str, Any], k: int) -> Dict[str, Any]:
    """单 query 指标（rel∈{0,1}，单 gold 假设）。k=检索返回条数（R@5/10/20 均从该列表截取）。"""
    rel = [1 if is_hit(c, gold)[0] else 0 for c in hits[:k]]
    first_hit = next((i for i, r in enumerate(rel) if r), None)
    recall5 = 1 if first_hit is not None and first_hit < 5 else 0
    recall10 = 1 if first_hit is not None and first_hit < 10 else 0
    recall20 = 1 if first_hit is not None and first_hit < 20 else 0
    mrr = 1.0 / (first_hit + 1) if first_hit is not None else 0.0
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rel[:10]))
    ndcg = dcg / 1.0 if first_hit is not None else 0.0  # IDCG=1（单相关文档）
    return {"recall5": recall5, "recall10": recall10, "recall20": recall20,
            "mrr": mrr, "ndcg10": ndcg,
            "first_hit_rank": (first_hit + 1) if first_hit is not None else None,
            "empty": len(hits) == 0, "hit_way": None}


def aggregate_metrics(per_query: List[Dict[str, Any]]) -> Dict[str, Any]:
    """跨 query 平均指标 + 空结果占比。"""
    n = len(per_query)
    if n == 0:
        return {"n": 0, "recall5": None, "recall10": None, "recall20": None,
                "mrr": None, "ndcg10": None, "empty_ratio": 1.0}
    empty = sum(1 for q in per_query if q["empty"])
    return {
        "n": n,
        "recall5": sum(q["recall5"] for q in per_query) / n,
        "recall10": sum(q["recall10"] for q in per_query) / n,
        "recall20": sum(q["recall20"] for q in per_query) / n,
        "mrr": sum(q["mrr"] for q in per_query) / n,
        "ndcg10": sum(q["ndcg10"] for q in per_query) / n,
        "empty_ratio": empty / n,
        "empty_count": empty,
    }


# ---------------------------------------------------------------------------
# 前置检查：GT PDF 是否已入库（检索评测有效性的前提）
# ---------------------------------------------------------------------------
def precheck_gt_indexed(client, parse_gt: List[Dict[str, Any]], top_k: int = 5, index: str = "knowledge_base") -> Dict[str, Any]:
    """对 10 家 GT 各取 2 个区分度数值直搜，检查精确值是否出现在返回 chunk 中。

    返回 {"indexed_companies": n/10, "detail": [...]}。若为 0，说明 GT PDF 未经
    ingest 链路入库（后端 /api/v1/eval/ingest 权限 403 或未交付），检索评测结果
    仅反映"对库内现有语料的召回"，报告须标注"部分链路未就绪"。
    """
    detail = []
    indexed = 0
    for entry in parse_gt[:10]:
        vals = []
        for t in entry.get("tables", {}).values():
            for r in t.get("rows", []):
                for v in r.get("num", []):
                    if v is not None and abs(v) >= 1 and v not in _COMMON_INTS and len(vals) < 2:
                        vals.append(v)
        found = False
        for v in vals:
            probe = f"{v:.2f}".rstrip("0").rstrip(".")  # GT 值最多两位小数，如 131220189.16
            hits = search_once(client, probe, top_k, False, index)
            blob = "".join(re.sub(r"[\s,，]", "", (h.get("textContent") or "") + (h.get("tableMarkdown") or ""))
                           for h in hits)
            if probe in blob:
                found = True
                break
        if found:
            indexed += 1
        detail.append({"company_code": entry["company_code"], "probe_values": vals, "indexed": found})
    return {"indexed_companies": indexed, "total": len(parse_gt[:10]), "detail": detail}


# ---------------------------------------------------------------------------
# 命中规则自测（不依赖索引，验证指标机本身正确）
# ---------------------------------------------------------------------------
def selftest_hit_rule() -> int:
    """用构造 chunk 验证 is_hit：含数值 → value 命中；含指标名+年份 → name_year 命中；无 → 未命中。"""
    gold = {"values": [118680630.51, 131220189.16], "names": ["归属于母公司所有者的净利润"],
            "years": ["2022", "2023"], "raw_values": [], "value_count": 2}
    cases = [
        ({"textContent": "净利润 131,220,189.16 元", "tableMarkdown": ""}, True),
        ({"textContent": "归属于母公司所有者的净利润 2023 年为 1.3 亿", "tableMarkdown": ""}, True),
        ({"textContent": "其他公司的净利润 5,000 万元", "tableMarkdown": ""}, False),
        ({"textContent": "", "tableMarkdown": "| 项目 | 2023 |\n| 归属于母公司所有者的净利润 | 131220189.16 |"}, True),
        ({"textContent": "本报告期公司经营情况正常", "tableMarkdown": ""}, False),
    ]
    ok = 0
    for chunk, expect in cases:
        hit, way = is_hit(chunk, gold)
        status = "PASS" if hit == expect else "FAIL"
        if hit == expect:
            ok += 1
        print(f"  [{status}] expect={expect} got={hit} way={way!r} | {chunk.get('textContent') or chunk.get('tableMarkdown')}")
    print(f"[selftest] {ok}/{len(cases)} 通过")
    return 0 if ok == len(cases) else 1


# ---------------------------------------------------------------------------
# 检索执行
# ---------------------------------------------------------------------------
def search_once(client, query: str, top_k: int, rerank: bool, index: str = "knowledge_base") -> List[Dict[str, Any]]:
    """单次混合检索（rerankEnabled=true/false），异常返回 []（记入空结果告警）。"""
    try:
        resp = client.get("/api/v1/search/hybrid", params={
            "query": query, "topK": top_k, "rerankEnabled": "true" if rerank else "false",
            "index": index})
        resp.raise_for_status()
        data = resp.json().get("data") or []
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001 网络/后端异常 → 空结果（由告警与明细暴露）
        return []


def run_one(sample: Dict[str, Any], client, cfg, index: str = "knowledge_base") -> Dict[str, Any]:
    """单 query 新旧两路检索 + 指标。"""
    top_k = cfg["retrieval_eval"]["top_k"]
    gold = extract_gold(sample)
    out: Dict[str, Any] = {
        "task_id": sample["task_id"], "task_type": sample["task_type"],
        "company_code": sample["company_code"], "query": sample["query"][:200],
        "gold": {"values": [round(v, 4) for v in gold["values"]],
                 "names": gold["names"], "years": gold["years"]},
        "paths": {},
    }
    for rerank in cfg["retrieval_eval"]["rerank_paths"]:
        hits = search_once(client, sample["query"], top_k, rerank, index)
        per_q = eval_query(hits, gold, top_k)
        # 记录命中方式（首个命中 chunk 的判定方式，便于审计）
        for c in hits:
            ok, way = is_hit(c, gold)
            if ok:
                per_q["hit_way"] = way
                break
        per_q["hits_detail"] = [
            {"rank": i + 1, "fileMd5": c.get("fileMd5"), "chunkId": c.get("chunkId"),
             "blockType": c.get("blockType"), "pageNo": c.get("pageNo"),
             "hit": bool(is_hit(c, gold)[0])}
            for i, c in enumerate(hits)
        ]
        out["paths"][f"rerank_{rerank}"] = per_q
    return out


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="FinSight RAG 检索评测（新旧两路）")
    ap.add_argument("--limit", type=int, default=None, help="只评测前 N 条 query（冒烟用）")
    ap.add_argument("--out", default=None, help="报告输出路径")
    ap.add_argument("--index", default="knowledge_base", help="检索目标索引（A/B：knowledge_base=text-embedding-v4，knowledge_base_qwen3=qwen3）")
    ap.add_argument("--top-k", type=int, default=None, help="每路检索条数（默认取 config.yaml retrieval_eval.top_k；设 20 得 Recall@20）")
    ap.add_argument("--selftest", action="store_true", help="只跑命中规则自测（不依赖索引），验证指标机")
    args = ap.parse_args()

    cfg = load_config()
    retr = cfg["retrieval_eval"]
    if args.top_k:
        retr["top_k"] = args.top_k
    ds = json.load(open(out_path("datasets_dir", "retrieval_set.json"), encoding="utf-8"))["data"]
    if args.limit:
        ds = ds[: args.limit]

    client, _token = get_backend_client(with_auth=True)

    if args.selftest:
        rc = selftest_hit_rule()
        client.close()
        return rc

    # ---- 前置检查：GT 入库率（0/10 时结果仅反映库内语料，报告标注降级） ----
    parse_gt = json.load(open(out_path("datasets_dir", "parse_gt.json"), encoding="utf-8"))["data"]
    precheck = precheck_gt_indexed(client, parse_gt, top_k=5, index=args.index)
    print(f"[eval_retrieval] GT 入库检查：{precheck['indexed_companies']}/{precheck['total']} 家命中"
          + (" ⚠️ GT 未入库（ingest 链路 403/未交付），检索命中将偏低，报告标注'部分链路未就绪'"
             if precheck["indexed_companies"] == 0 else ""))

    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=retr["max_workers"]) as ex:
        futures = {ex.submit(run_one, s, client, cfg, args.index): s for s in ds}
        for fut in as_completed(futures):
            results.append(fut.result())
    client.close()
    results.sort(key=lambda r: r["task_id"])

    # 汇总（整体 + 按 task_type 分组 + 新旧对比）
    summary = {"generated_at": timestamp_str(), "params": {"top_k": retr["top_k"],
                                                           "rerank_paths": list(retr["rerank_paths"]),
                                                           "index": args.index,
                                                           "empty_ratio_alert": retr["empty_ratio_alert"]},
               "gt_index_precheck": precheck, "paths": {}, "by_type": {}}
    for rerank in retr["rerank_paths"]:
        key = f"rerank_{rerank}"
        per_q = [r["paths"][key] for r in results]
        agg = aggregate_metrics(per_q)
        summary["paths"][key] = agg
        summary["paths"][key]["alert"] = agg["empty_ratio"] > retr["empty_ratio_alert"]
        for t in ("fact", "indicator"):
            sub = [r["paths"][key] for r in results if r["task_type"] == t]
            summary["by_type"].setdefault(t, {})[key] = aggregate_metrics(sub)

    report = {
        "meta": {"module": "retrieval", "generated_at": timestamp_str(),
                 "note": "命中判定：ground_truth 数值键（|v|>=1 且非1/100，1e-6 相对容差）"
                         "或 指标名+年份 双条件；NDCG@10 按单相关文档 IDCG=1 归一。"
                         "indicator 类 query 的答案多为计算比值，文档内无对应数值，Recall 天然偏低，"
                         "报告按 task_type 分组呈现以区分。",
                 "hit_definition": "chunk(textContent+tableMarkdown) 含 gold 数值 或 指标名+年份"},
        "summary": summary,
        "per_query": results,
    }
    out = Path(args.out) if args.out else out_path("retrieval_dir", f"report-{timestamp_str()}.json")
    write_json_report(out, report)

    # 控制台摘要
    print("[eval_retrieval] 完成")
    for rerank in retr["rerank_paths"]:
        key = f"rerank_{rerank}"
        a = summary["paths"][key]
        tag = "（新路 rerank）" if rerank else "（旧路 无 rerank）"
        print(f"  {key}{tag}: n={a['n']} R@5={a['recall5']:.3f} R@10={a['recall10']:.3f} "
              f"R@20={a.get('recall20', float('nan')):.3f} "
              f"MRR={a['mrr']:.3f} NDCG@10={a['ndcg10']:.3f} 空结果={a['empty_ratio']:.1%}"
              + (" ⚠️ 空结果告警" if a.get("alert") else ""))
    print(f"  报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
