# -*- coding: utf-8 -*-
"""FinSight RAG M4 评测 —— 数据准备（prepare_datasets.py）

职责：
1. FinAR-Bench dev.txt → parse_gt（10 家三大表 DataFrame 字典 + 数值化单元格）
   + retrieval_set（instances 的 task 作 query、ground_truth 作答案，fact/indicator 共 120 条）
   + pdf_paths（file_path basename → 实际 PDF 绝对路径映射）；
2. FinQA dev.json → finqa_set（question / answer_clean / table_markdown：
   二维数组转 markdown，单元格去 $ 前缀以便 calc 引擎解析）；
3. 答案清洗（唯一口径，写入报告）：去 $、逗号、%→÷100、million/thousand 量级、去单位 → float；
4. 全部输出到 scripts/eval/datasets/*.json 缓存（带 meta 版本信息）。

用法：
    python prepare_datasets.py [--refresh]     # --refresh 强制重算（默认命中缓存则复用）

输出（scripts/eval/datasets/）：
    parse_gt.json       10 家三大表 GT（每表 years + rows[{name, raw[], num[]}]）
    retrieval_set.json  120 条 fact/indicator 检索样本
    pdf_paths.json      {company_code: pdf 绝对路径}
    finqa_set.json      883 条 FinQA 样本
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from common import (SCRIPT_DIR, clean_number, load_config, md_table_to_rows,
                    normalize_year, norm_row_name, out_path, project_path)

# 三大表规范名（FinAR-Bench 表分段名，见 dev.txt '# ' 切分）
TABLE_NAMES = ("利润表", "资产负债表", "现金流量表")


# ---------------------------------------------------------------------------
# FinAR-Bench
# ---------------------------------------------------------------------------
def split_three_statements(table_md: str) -> Dict[str, str]:
    """按 '# ' 切三大表 Markdown → {表名: 表体 Markdown}（设计稿 parse_gt 同款）。"""
    segs = table_md.split("\n# ")
    out: Dict[str, str] = {}
    for seg in segs:
        name = seg.splitlines()[0].lstrip("# ").strip()
        out[name] = seg
    return out


def build_parse_gt_entry(rec: Dict[str, Any], pdf_dir: Path, company_code: str) -> Dict[str, Any]:
    """单家 dev.txt 记录 → parse_gt 条目（三大表 years + rows[{name, raw, num}]）。

    rows 的 raw/num 数组与 years 一一对应（raw 保留原字符串用于检索 gold 展示，
    num 为清洗后 float，用于解析评测单元格正确率）。
    """
    tables: Dict[str, Any] = {}
    for name, md in split_three_statements(rec["table"]).items():
        rows_raw = md_table_to_rows(md)
        if not rows_raw:
            continue
        header = rows_raw[0]
        years = [normalize_year(c) for c in header[1:]]
        # 去除无年份的冗余列（GT 表头如 项目|2023年12月31日|2022年12月31日）
        year_idx = [i for i, y in enumerate(years) if y]
        years = [years[i] for i in year_idx]
        rows: List[Dict[str, Any]] = []
        for r in rows_raw[1:]:
            name_cell = r[0].strip()
            if not name_cell:
                continue
            raw_vals = [r[i + 1].strip() for i in year_idx]
            num_vals = [clean_number(v) for v in raw_vals]
            rows.append({"name": name_cell, "raw": raw_vals, "num": num_vals})
        tables[name] = {"years": years, "rows": rows}
    pdf_basename = Path(rec["file_path"]).name
    pdf_path = pdf_dir / pdf_basename
    return {
        "company_code": company_code,
        "company": rec["instances"][0]["company"] if rec["instances"] else "",
        "pdf_basename": pdf_basename,
        "pdf_path": str(pdf_path),
        "pdf_exists": pdf_path.exists(),
        "tables": tables,
    }


def build_retrieval_set(recs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """instances → 检索样本（task_type ∈ {fact, indicator}，合计 120 条）。

    每条保留 ground_truth 原文 markdown，供检索命中判定（值/指标名+年份）。
    """
    samples: List[Dict[str, Any]] = []
    for rec in recs:
        for inst in rec["instances"]:
            if inst.get("task_type") not in ("fact", "indicator"):
                continue  # reasoning 类 ground_truth 为条件表，不参与检索评测
            samples.append({
                "task_id": inst["task_id"],
                "query": inst["task"],
                "ground_truth": inst["ground_truth"],
                "task_type": inst["task_type"],
                "task_num": inst["task_num"],
                "company": inst["company"],
                "company_code": inst["company_code"],
            })
    return samples


# ---------------------------------------------------------------------------
# FinQA
# ---------------------------------------------------------------------------
def norm_finqa_cell(cell: str) -> str:
    """FinQA 单元格归一化：去 $/¥ 前缀、百分比重复格式、括号脏值。

    FinQA 部分单元格格式脏：
    - "27.3% ( 27.3 % )"（百分比重复）→ "27.3%"
    - "-3(3)"（括号脏值）→ "-3"
    - "$ 40444920" → "40444920"
    行标签（如 "visa inc. ( 1 )"）原样保留，保证 LLM lookup 的行名可读。
    """
    c = cell.strip()
    # 百分比重复格式："27.3% ( 27.3 % )" / "27.3 % (27.3%)"
    m = re.match(r"^\s*([-+]?[\d,]+(?:\.\d+)?)\s*%\s*\(", c, flags=re.IGNORECASE)
    if m:
        return m.group(1) + "%"
    # 括号脏值（数值后跟括号）："-3(3)" → "-3"
    m = re.match(r"^\s*([-+]?\d[\d,]*(?:\.\d+)?)\s*\(", c)
    if m:
        return m.group(1)
    # 去 $/¥ 前缀（仅当剩余部分为数值）
    if "$" in c or "¥" in c:
        c2 = c.replace("$", "").replace("¥", "").replace(" ", "")
        if re.search(r"\d", c2):
            return c2
    return c


def _strip_col_unit(header_cell: str) -> str:
    """剥离 FinQA 列头单位括号（"( in millions )" 等），避免 calc 引擎跨列单位不一致报错。

    FinQA 不同列单位不同（in millions / in thousands），calc 引擎对单位不一致的运算报错；
    剥离后 lookup 返回原始数值（保留列单位语义），与 FinQA 答案（原始单位数值）口径一致。
    """
    return re.sub(
        r"\s*\(\s*(?:in\s+)?(?:millions|thousands|billions|millions?\s+of\s+(?:dollars|us\s*dollars)?)\s*\)\s*$",
        "", header_cell, flags=re.IGNORECASE)


def finqa_table_to_markdown(table_2d: List[List[str]]) -> str:
    """FinQA 二维数组 → Markdown 表格（表头去 $ 前缀 + 剥离列头单位括号）。"""
    lines = []
    for i, row in enumerate(table_2d):
        cells = [norm_finqa_cell(c) for c in row]
        if i == 0:
            # 表头剥离列单位（保留列名本体）
            cells = [_strip_col_unit(c) for c in cells]
        lines.append("| " + " | ".join(cells) + " |")
        if i == 0:
            lines.append("|" + "---|" * len(cells))
    return "\n".join(lines)


def build_finqa_set(data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """FinQA dev.json → finqa_set（answer 清洗 + table_markdown + LLM 提示用 schema）。"""
    samples: List[Dict[str, Any]] = []
    for d in data:
        qa = d["qa"]
        answer_raw = str(qa.get("answer", "")).strip()
        answer_clean = clean_number(answer_raw)
        tbl = d.get("table") or []
        header = [str(c) for c in tbl[0]] if tbl else []
        row_names = [str(r[0]).strip() for r in tbl[1:]] if len(tbl) > 1 else []
        samples.append({
            "id": d.get("id", ""),
            "filename": d.get("filename", ""),
            "question": qa.get("question", ""),
            "answer_raw": answer_raw,
            "answer_clean": answer_clean,          # None = 非数值答案（EM 计失败）
            "gold_pct": "%" in answer_raw,          # % 答案：EM 时 pred/100 对齐
            "columns": header,
            "row_names": row_names,
            "table_markdown": finqa_table_to_markdown(tbl),
        })
    return samples


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="FinSight RAG 评测数据准备")
    ap.add_argument("--refresh", action="store_true", help="强制重算（默认命中缓存则复用）")
    args = ap.parse_args()

    cfg = load_config()
    ds_dir = out_path("datasets_dir", ".")
    targets = ["parse_gt.json", "retrieval_set.json", "pdf_paths.json", "finqa_set.json"]

    if not args.refresh and all((ds_dir / t).exists() for t in targets):
        print("[prepare_datasets] 命中缓存，直接复用（--refresh 可强制重算）")
        for t in targets:
            j = json.load(open(ds_dir / t, encoding="utf-8"))
            print(f"  {t}: {len(j) if isinstance(j, list) else 'ok'}")
        return 0

    # ---- 1. FinAR-Bench ----
    dev_txt = project_path(cfg["data"]["finar_dev"])
    pdf_dir = project_path(cfg["data"]["finar_pdf_dir"])
    recs = [json.loads(l) for l in open(dev_txt, encoding="utf-8").read().splitlines() if l.strip()]
    if len(recs) != 10:
        print(f"[prepare_datasets] 警告：dev.txt 期望 10 家，实际 {len(recs)} 家")

    parse_gt: List[Dict[str, Any]] = []
    pdf_paths: Dict[str, str] = {}
    for rec in recs:
        inst0 = rec["instances"][0] if rec["instances"] else {}
        company_code = inst0.get("company_code", Path(rec["file_path"]).stem)
        entry = build_parse_gt_entry(rec, pdf_dir, company_code)
        parse_gt.append(entry)
        pdf_paths[company_code] = entry["pdf_path"]

    retrieval_set = build_retrieval_set(recs)

    # ---- 2. FinQA ----
    finqa_raw = json.load(open(project_path(cfg["data"]["finqa_dev"]), encoding="utf-8"))
    finqa_set = build_finqa_set(finqa_raw)

    # ---- 3. 落盘（UTF-8，中文不转义） ----
    meta = {
        "dataset_version": "FinAR-Bench-dev-v1 + FinQA-dev-v1",
        "generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "note": "FinQA answer 清洗口径：去$、逗号、%→÷100、million/thousand 量级；"
                "非数值答案 answer_clean=None（EM 计失败）。FinQA table_markdown 单元格已去 $ 前缀（calc 引擎不识别）。",
    }
    write = {
        "parse_gt.json": parse_gt,
        "retrieval_set.json": retrieval_set,
        "pdf_paths.json": pdf_paths,
        "finqa_set.json": finqa_set,
    }
    for name, obj in write.items():
        payload = {"meta": meta, "data": obj} if name != "pdf_paths.json" else {"meta": meta, "data": obj}
        with open(ds_dir / name, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print(f"[prepare_datasets] 写出 {ds_dir / name}")

    # ---- 4. 摘要 ----
    n_gt_rows = sum(len(t["rows"]) for e in parse_gt for t in e["tables"].values())
    n_gt_tables = sum(len(e["tables"]) for e in parse_gt)
    n_pdf_missing = sum(1 for e in parse_gt if not e["pdf_exists"])
    n_nonnum = sum(1 for s in finqa_set if s["answer_clean"] is None)
    print(f"\n[prepare_datasets] 摘要：")
    print(f"  解析 GT：{len(parse_gt)} 家 / {n_gt_tables} 张表 / {n_gt_rows} 行（PDF 缺失 {n_pdf_missing} 份）")
    print(f"  检索样本：{len(retrieval_set)} 条 "
          f"(fact={sum(1 for s in retrieval_set if s['task_type']=='fact')}, "
          f"indicator={sum(1 for s in retrieval_set if s['task_type']=='indicator')})")
    print(f"  FinQA：{len(finqa_set)} 条（非数值答案 {n_nonnum} 条，占 {n_nonnum / max(len(finqa_set), 1):.1%}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
