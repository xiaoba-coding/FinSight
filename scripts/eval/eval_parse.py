# -*- coding: utf-8 -*-
"""FinSight RAG M4 评测 —— 解析评测（eval_parse.py）

链路：对 10 家 GT 的 PDF 直调 8801 /parse（不落库、无权限概念、天然隔离），
将解析出的 table 块与 FinAR-Bench 三大表 GT 做对齐评测。

指标（见 docs/08-评测方案.md §4.1）：
1. 表格还原 F1：解析 table 块归属 GT 表类型（利润表/资产负债表/现金流量表，按行名重叠度
   分类、多块合并），行按指标名最长公共子串>0.6 对齐、列按年份正则对齐；
   P=匹配行/解析行，R=匹配行/GT行，F1=2PR/(P+R)；
2. 单元格数值正确率：对齐行列后逐格比较（去千分位转 float，容差 1e-9 相对防浮点噪声）；
   另单列覆盖率（GT 数值格中被解析恢复的比例），缺失格不计入正确率分母；
3. 页文本召回：解析块覆盖的不同 pageNo 数 / PDF 物理页数（pypdf），上限 1.0。

失败样本（解析 HTTP 错/缺表/PDF 读不了）入豁免清单，不中断整体。

用法：
    python eval_parse.py [--limit N] [--refresh-gt] [--out docs/eval/parse/report-<ts>.json]
输出：docs/eval/parse/report-<时间戳>.json（含汇总 + 逐家明细 + 豁免清单）
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from common import (clean_number, get_parse_client, load_config, longest_common_substring_ratio,
                    md_table_to_rows, normalize_year, norm_row_name, out_path,
                    project_path, timestamp_str, write_json_report)

# ---------------------------------------------------------------------------
# GT 重建：缓存 JSON → DataFrame 字典
# ---------------------------------------------------------------------------
def gt_table_to_df(t: Dict[str, Any]) -> pd.DataFrame:
    """parse_gt 缓存条目（years+rows）→ DataFrame（行=指标名，列=年份，值为 float）。"""
    rows = {}
    for r in t["rows"]:
        rows[r["name"]] = [None if v is None else v for v in r["num"]]
    return pd.DataFrame.from_dict(rows, orient="index", columns=t["years"])


# ---------------------------------------------------------------------------
# 解析块处理
# ---------------------------------------------------------------------------
def block_rows(block: Dict[str, Any]) -> List[List[str]]:
    """table 块 → 行列表（md_table_to_rows 已去分隔行）。"""
    md = block.get("tableMarkdown") or ""
    return md_table_to_rows(md)


def block_has_year_header(rows: List[List[str]]) -> bool:
    """块首行是否含年份列（决定列对齐方式：表头年份 vs 末尾位置映射）。"""
    if not rows:
        return False
    return any(normalize_year(c) is not None for c in rows[0][1:]) or "项目" in rows[0][0]


def block_value_cols(rows: List[List[str]], gt_years: List[str]) -> List[int]:
    """块的值列下标：表头含年份 → 按年份定位；无表头续块 → 末尾 len(gt_years) 列。

    返回与 gt_years 顺序一致的列下标列表（无对应列填 -1）。
    """
    if not rows:
        return [-1] * len(gt_years)
    header = rows[0]
    # 优先：表头年份定位
    if block_has_year_header(rows):
        idx = []
        for y in gt_years:
            found = -1
            for j, c in enumerate(header[1:], start=1):
                if normalize_year(c) == y:
                    found = j
                    break
            idx.append(found)
        if any(i >= 0 for i in idx):
            return idx
    # 兜底：无表头续块，按末尾位置映射（行结构：名称 | (附注) | 值…）
    n = max((len(r) for r in rows), default=0)
    return [n - len(gt_years) + k for k in range(len(gt_years))]


def block_row_names(rows: List[List[str]]) -> List[str]:
    """块内数据行（首行若为表头则跳过）的归一化指标名。"""
    names = []
    start = 1 if block_has_year_header(rows) else 0
    for r in rows[start:]:
        if r and r[0].strip():
            names.append(norm_row_name(r[0]))
    return names


def row_match_score(norm_a: str, gt_names: List[str], threshold: float) -> Tuple[Optional[str], float]:
    """归一化指标名 vs GT 指标名集合：最长公共子串占比 > threshold 且唯一 → (匹配名, 分数)。"""
    best, best_score = None, 0.0
    for g in gt_names:
        s = longest_common_substring_ratio(norm_a, g)
        if s > best_score:
            best, best_score = g, s
    if best is not None and best_score > threshold:
        return best, best_score
    return None, 0.0


# ---------------------------------------------------------------------------
# 单家评测
# ---------------------------------------------------------------------------
def eval_one_company(entry: Dict[str, Any], client, cfg) -> Dict[str, Any]:
    """单家公司：解析 PDF → 表格块分类 → 逐表对齐评测。失败样本入豁免清单。"""
    company_code = entry["company_code"]
    result: Dict[str, Any] = {
        "company_code": company_code,
        "company": entry.get("company", ""),
        "pdf_path": entry.get("pdf_path", ""),
        "parse_ok": False,
        "tables": {},
        "page_recall": None,
        "exemptions": [],
    }
    if not entry.get("pdf_exists"):
        result["exemptions"].append({"company_code": company_code, "reason": "PDF 文件不存在"})
        return result

    # ---- 1. 直调 8801 /parse ----
    try:
        resp = client.post("/parse", json={"filePath": entry["pdf_path"], "language": "auto"})
        resp.raise_for_status()
        blocks = resp.json().get("blocks", [])
    except Exception as exc:  # noqa: BLE001
        result["exemptions"].append({"company_code": company_code, "reason": f"解析调用失败: {exc}"})
        return result
    result["parse_ok"] = True

    table_blocks = [b for b in blocks if b.get("blockType") == "table" and b.get("tableMarkdown")]
    result["block_count"] = len(blocks)
    result["table_block_count"] = len(table_blocks)

    # ---- 2. 表格块分类（按行名与 GT 表类型的重叠度） ----
    gt_tables = entry["tables"]  # {类型: {years, rows}}
    parsed_by_type: Dict[str, List[Dict[str, Any]]] = {t: [] for t in gt_tables}
    gt_names_by_type = {t: [norm_row_name(r["name"]) for r in gt_tables[t]["rows"]] for t in gt_tables}

    for blk in table_blocks:
        rows = block_rows(blk)
        names = block_row_names(rows)
        if not names:
            continue
        best_type, best_hits = None, 0
        for tname, gt_names in gt_names_by_type.items():
            hits = sum(1 for n in names
                       if row_match_score(n, gt_names, cfg["parse_eval"]["row_lcs_threshold"])[0])
            if hits > best_hits:
                best_type, best_hits = tname, hits
        if best_type is not None and best_hits >= cfg["parse_eval"]["min_table_overlap"]:
            parsed_by_type[best_type].append({"rows": rows, "page": blk.get("pageNo")})
        # 未分类块（如其他报表/附注表）：忽略，不参与三大表指标

    # ---- 3. 逐表对齐评测 ----
    total_gt = total_parsed = total_matched = 0
    total_compared = total_correct = total_gt_cells = 0
    table_stats = {}
    for tname, gt in gt_tables.items():
        stats = eval_one_table(tname, gt, parsed_by_type[tname], cfg)
        table_stats[tname] = stats
        total_gt += stats["gt_rows"]
        total_parsed += stats["parsed_rows"]
        total_matched += stats["matched_rows"]
        total_compared += stats["compared_cells"]
        total_correct += stats["correct_cells"]
        total_gt_cells += stats["gt_cells"]
        if stats["missing"]:
            result["exemptions"].append({
                "company_code": company_code, "table": tname,
                "reason": f"缺少 {stats['missing']} 张解析块（GT 表存在但解析未匹配）"})
    result["tables"] = table_stats

    # ---- 4. 页文本召回（pypdf 物理页数） ----
    if cfg["parse_eval"]["page_recall"]:
        try:
            import pypdf
            with open(entry["pdf_path"], "rb") as f:
                n_pages = len(pypdf.PdfReader(f).pages)
            parsed_pages = len({b.get("pageNo") for b in blocks if b.get("pageNo")})
            result["page_recall"] = min(1.0, parsed_pages / max(n_pages, 1))
            result["pdf_pages"] = n_pages
            result["parsed_pages"] = parsed_pages
        except Exception as exc:  # noqa: BLE001
            result["exemptions"].append({"company_code": company_code, "reason": f"页数统计失败: {exc}"})

    # ---- 汇总 ----
    result["agg"] = {
        "gt_rows": total_gt, "parsed_rows": total_parsed, "matched_rows": total_matched,
        "gt_cells": total_gt_cells,
        "f1": f1(total_matched, total_parsed, total_gt),
        "cell_compared": total_compared, "cell_correct": total_correct,
        "cell_accuracy": total_correct / total_compared if total_compared else None,
        "cell_coverage": total_compared / total_gt_cells if total_gt_cells else None,
    }
    return result


def eval_one_table(tname: str, gt: Dict[str, Any], blocks: List[Dict[str, Any]],
                   cfg) -> Dict[str, Any]:
    """单表：行/列对齐 + 结构 F1 + 单元格正确率/覆盖率。

    行对齐：GT 指标名 vs 解析行名（跨块合并，最长公共子串 > 0.6，贪心唯一匹配）。
    列对齐：GT 年份 → 解析块值列（表头年份 / 末尾位置映射，见 block_value_cols）。
    """
    gt_rows = [r["name"] for r in gt["rows"]]
    gt_years = gt["years"]
    gt_names = [norm_row_name(n) for n in gt_rows]
    threshold = cfg["parse_eval"]["row_lcs_threshold"]

    # 解析行（跨块合并，去重保留首个非空）
    parsed_items: List[Dict[str, Any]] = []  # {norm, orig, block_idx, value_cols}
    seen = set()
    for bi, blk in enumerate(blocks):
        rows = blk["rows"]
        value_cols = block_value_cols(rows, gt_years)
        start = 1 if block_has_year_header(rows) else 0
        for r in rows[start:]:
            if not r or not r[0].strip():
                continue
            n = norm_row_name(r[0])
            if n in seen:
                continue
            seen.add(n)
            parsed_items.append({"norm": n, "orig": r[0].strip(), "block_idx": bi, "value_cols": value_cols,
                                 "cells": r})

    # 行对齐：全局贪心（分数降序）——先精确匹配（分数 1.0），再最长公共子串 > 阈值。
    # 相比"逐 GT 行取最优"，可避免 负债合计 误配 长期负债合计 这类子串歧义。
    pairs = []
    for gi, gname in enumerate(gt_names):
        for pi, p in enumerate(parsed_items):
            if p["norm"] == gname:
                score = 1.0  # 精确匹配优先
            else:
                score = longest_common_substring_ratio(p["norm"], gname)
            if score > threshold:
                pairs.append((score, gi, pi))
    pairs.sort(key=lambda x: -x[0])
    matched_pairs: List[Tuple[str, Dict[str, Any]]] = []
    used_p, used_g = set(), set()
    for score, gi, pi in pairs:
        if gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        matched_pairs.append((gt_rows[gi], parsed_items[pi]))

    # 单元格比较
    compared = correct = 0
    gt_cells = 0
    detail_mismatch: List[Dict[str, Any]] = []
    gt_num_by_row = {norm_row_name(r["name"]): r["num"] for r in gt["rows"]}
    for gname, p in matched_pairs:
        gnum = gt_num_by_row.get(gname, [None] * len(gt_years))
        for k, y in enumerate(gt_years):
            gt_v = gnum[k] if k < len(gnum) else None
            if gt_v is None:
                continue
            gt_cells += 1
            col = p["value_cols"][k] if k < len(p["value_cols"]) else -1
            pv = clean_number(p["cells"][col]) if 0 <= col < len(p["cells"]) else None
            if pv is None:
                continue  # 解析缺失：不计入正确率分母（覆盖率体现）
            compared += 1
            ok = abs(pv - gt_v) <= 1e-9 * max(1.0, abs(gt_v))
            if ok:
                correct += 1
            elif len(detail_mismatch) < 50:
                detail_mismatch.append({
                    "row": gname, "year": y, "gt": gt_v,
                    "parsed_raw": p["cells"][col] if 0 <= col < len(p["cells"]) else None,
                    "parsed": pv})

    matched = len(matched_pairs)
    n_parsed = len(parsed_items)
    n_gt = len(gt_rows)
    return {
        "gt_rows": n_gt, "parsed_rows": n_parsed, "matched_rows": matched,
        "precision": matched / n_parsed if n_parsed else 0.0,
        "recall": matched / n_gt if n_gt else 0.0,
        "f1": f1(matched, n_parsed, n_gt),
        "gt_cells": gt_cells, "compared_cells": compared, "correct_cells": correct,
        "cell_accuracy": correct / compared if compared else None,
        "cell_coverage": compared / gt_cells if gt_cells else None,
        "missing": "GT存在" if n_gt and not n_parsed else "",
        "mismatch_samples": detail_mismatch,
    }


def f1(matched: int, n_parsed: int, n_gt: int) -> Optional[float]:
    """行对齐 F1：2*P*R/(P+R)，无行可评时返回 None。"""
    if n_parsed == 0 or n_gt == 0:
        return None
    p = matched / n_parsed
    r = matched / n_gt
    return 2 * p * r / (p + r) if (p + r) > 0 else 0.0


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
def aggregate(results: List[Dict[str, Any]], cfg) -> Dict[str, Any]:
    """跨公司汇总：F1/正确率按行/格加权，豁免清单收集。"""
    tg = tp = tm = 0
    cc = ck = 0
    gc = 0  # GT 数值格总数（覆盖率分母）
    page_recalls = [r["page_recall"] for r in results if r.get("page_recall") is not None]
    exempt = []
    for r in results:
        a = r.get("agg")
        if a:
            tg += a["gt_rows"]; tp += a["parsed_rows"]; tm += a["matched_rows"]
            cc += a["cell_compared"]; ck += a["cell_correct"]
            gc += a.get("gt_cells", 0)
        exempt.extend(r.get("exemptions", []))
    return {
        "companies": len(results),
        "companies_ok": sum(1 for r in results if r["parse_ok"]),
        "f1": f1(tm, tp, tg),
        "precision": tm / tp if tp else None,
        "recall": tm / tg if tg else None,
        "cell_accuracy": ck / cc if cc else None,
        "cell_coverage": cc / gc if gc else None,
        "page_recall": (sum(page_recalls) / len(page_recalls)) if page_recalls else None,
        "page_recall_n": len(page_recalls),
        "exemption_count": len(exempt),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="FinSight RAG 解析评测")
    ap.add_argument("--limit", type=int, default=None, help="只评测前 N 家公司（冒烟用）")
    ap.add_argument("--out", default=None, help="报告输出路径（默认 docs/eval/parse/report-<ts>.json）")
    args = ap.parse_args()

    cfg = load_config()
    ds_path = out_path("datasets_dir", "parse_gt.json")
    parse_gt = json.load(open(ds_path, encoding="utf-8"))["data"]
    if args.limit:
        parse_gt = parse_gt[: args.limit]

    client = get_parse_client()
    pe = cfg["parse_eval"]
    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=pe["max_workers"]) as ex:
        futures = {ex.submit(eval_one_company, e, client, cfg): e for e in parse_gt}
        for fut in as_completed(futures):
            entry = futures[fut]
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                results.append({
                    "company_code": entry["company_code"], "company": entry.get("company", ""),
                    "parse_ok": False, "tables": {}, "page_recall": None,
                    "exemptions": [{"company_code": entry["company_code"], "reason": f"评测异常: {exc}"}],
                })
    client.close()
    results.sort(key=lambda r: r["company_code"])

    summary = aggregate(results, cfg)
    report = {
        "meta": {
            "module": "parse",
            "generated_at": timestamp_str(),
            "params": {"row_lcs_threshold": pe["row_lcs_threshold"],
                       "min_table_overlap": pe["min_table_overlap"],
                       "page_recall": pe["page_recall"]},
            "note": "表格还原F1按行对齐（LCS>0.6）；单元格正确率=正确格/可比格（缺失格另计覆盖率）；"
                    "页文本召回=解析pageNo数/pypdf物理页数。",
        },
        "summary": summary,
        "per_company": results,
    }
    out = Path(args.out) if args.out else out_path("parse_dir", f"report-{timestamp_str()}.json")
    write_json_report(out, report)

    # 控制台摘要
    s = summary
    print("[eval_parse] 完成")
    print(f"  公司数：{s['companies']}（解析成功 {s['companies_ok']}，豁免 {s['exemption_count']}）")
    print(f"  表格还原 F1：{s['f1']:.4f}（P={s['precision']:.4f} R={s['recall']:.4f}）" if s['f1'] is not None else "  表格还原 F1：无行可评")
    print(f"  单元格正确率：{s['cell_accuracy']:.4f}" if s['cell_accuracy'] is not None else "  单元格正确率：无可比格")
    print(f"  单元格覆盖率：{s['cell_coverage']:.4f}")
    if s["page_recall"] is not None:
        print(f"  页文本召回：{s['page_recall']:.4f}（{s['page_recall_n']} 家）")
    print(f"  报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
