# -*- coding: utf-8 -*-
"""FinAR-Bench Task1 信息抽取评测（eval_finar_extract.py）

对标论文（arXiv:2506.07315）Task 1（Information Extraction）官方口径：
    输入：公司财务报报表（GT 标准报表 markdown）+ 任务描述（要抽取的科目）；
    输出：LLM 生成 markdown 表（列头 项目,2022,2023）；
    评测：官方修改版 RMS Precision/Recall（θ=0 精确匹配，τ=1，匈牙利分配）vs GT。

与本项目既有 fact 评测的区别：
    - 既有 eval_retrieval 的 R@5 是"检索命中率"（KNN 召回），不是抽取精度；
    - 本脚本评测"LLM 从报表中准确读出指定科目数值"的结构化抽取精度，
      即官方 Task1 的 P/R，可直接对标 GPT-o1 100.00/100.00 等 SOTA。

用法：
    python eval_finar_extract.py [--split dev|test|both] [--limit N] [--max-workers W]
                                 [--theta 0.0] [--out path]
输出：docs/eval/finar/extract-<split>-<ts>.json（汇总 + 逐任务明细 + 按规模分组）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (clean_number, get_deepseek_config, load_config, md_table_to_rows,
                    norm_row_name, normalize_year, out_path, timestamp_str, write_json_report)
from rms_eval import aggregate_pr, clean_value, rms_pr

FINAR_DEV = Path(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\dev.txt")
FINAR_TEST = Path(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\test.txt")

EXTRACT_SYSTEM = (
    "你是金融数据分析助手。给定一家公司的财务报表（markdown 表格）与抽取任务，"
    "请从报表中准确读出任务要求的科目在 2022 与 2023 年的数值。\n"
    "严格要求：\n"
    "1. 只输出一个 markdown 表格，不要任何解释文字；\n"
    "2. 列头必须为：| 项目 | 2022 | 2023 |；\n"
    "3. 每个科目一行，数值保持原始精度（可带千分位）；\n"
    "4. 报表中没有的科目输出 0 或留空都不行——请在报表中查找最接近的科目名；"
    "若确实无法找到对应科目，数值填 0。"
)


def load_finar(path: Path) -> List[Dict[str, Any]]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def build_prompt(task: str, table_md: str) -> str:
    return (f"【财务报表】\n{table_md}\n\n【抽取任务】\n{task}\n\n"
            f"请按 markdown 表格输出（列头：| 项目 | 2022 | 2023 |）：")


def llm_extract(prompt: str, ds_cfg: Dict[str, str], max_tokens: int = 1200,
                temperature: float = 0.0, retries: int = 3) -> Tuple[Optional[str], str]:
    """调 DeepSeek 抽取（带指数退避重试，抗 API 偶发断连）。返回 (raw_text, err)。"""
    last_err = ""
    for attempt in range(retries):
        try:
            resp = httpx.post(
                ds_cfg["url"] + "/chat/completions",
                headers={"Authorization": f"Bearer {ds_cfg['key']}"},
                json={"model": ds_cfg["model"],
                      "messages": [{"role": "system", "content": EXTRACT_SYSTEM},
                                   {"role": "user", "content": prompt}],
                      "temperature": temperature, "max_tokens": max_tokens},
                timeout=120)
            if resp.status_code != 200:
                last_err = f"llm_http_{resp.status_code}"
            else:
                return resp.json()["choices"][0]["message"]["content"], ""
        except Exception as exc:  # noqa: BLE001
            last_err = f"llm_error:{str(exc)[:60]}"
        if attempt < retries - 1:
            import time
            time.sleep(2 * (attempt + 1))
    return None, last_err


# ---------------------------------------------------------------------------
# 输出解析：markdown 表 → 数据点（行名+年份 key，顺序无关）
# ---------------------------------------------------------------------------


def parse_fact_points(md: str) -> List[Tuple[str, Any]]:
    """fact 表（| 项目 | 2022 | 2023 |）→ [(key=行名归一化+年份, value)]。"""
    rows = md_table_to_rows(md)
    if not rows:
        return []
    header = [c.strip() for c in rows[0]]
    years = [normalize_year(h) for h in header[1:]]
    points: List[Tuple[str, Any]] = []
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        name = norm_row_name(r[0])
        if not name:
            continue
        for y, v in zip(years, r[1:]):
            if not y:
                continue
            val = clean_value(v)
            if val is None:
                continue
            points.append((f"{name}{y}", val))
    return points


def parse_llm_output(text: str) -> List[Tuple[str, Any]]:
    """LLM 输出 → 数据点。依次尝试：markdown → CSV → JSON。"""
    if not text:
        return []
    points = parse_fact_points(text)
    if points:
        return points
    # CSV（列头 项目,2022,2023）
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines and "," in lines[0]:
        try:
            header = [c.strip() for c in lines[0].split(",")]
            years = [normalize_year(h) for h in header[1:]]
            out: List[Tuple[str, Any]] = []
            for ln in lines[1:]:
                cells = [c.strip() for c in ln.split(",")]
                if not cells or not cells[0]:
                    continue
                name = norm_row_name(cells[0])
                for y, v in zip(years, cells[1:]):
                    val = clean_value(v)
                    if y and val is not None:
                        out.append((f"{name}{y}", val))
            return out
        except Exception:  # noqa: BLE001
            pass
    # JSON 数组
    try:
        obj = json.loads(text)
        if isinstance(obj, list):
            out = []
            for it in obj:
                if isinstance(it, dict):
                    name = norm_row_name(it.get("项目") or it.get("item") or it.get("Item") or "")
                    for k, v in it.items():
                        y = normalize_year(k)
                        val = clean_value(v)
                        if name and y and val is not None:
                            out.append((f"{name}{y}", val))
                elif isinstance(it, (list, tuple)) and len(it) >= 2:
                    name = norm_row_name(str(it[0]))
                    for k, v in zip(range(1, len(it)), it[1:]):
                        pass  # JSON 数组无列头，年份不可知，跳过
            return out
    except Exception:  # noqa: BLE001
        pass
    return []


def parse_gt_points(gt_text: str) -> List[Tuple[str, Any]]:
    """GT fact 表 → 数据点（与 parse_fact_points 同构）。"""
    return parse_fact_points(gt_text)


# ---------------------------------------------------------------------------
# 单任务评测
# ---------------------------------------------------------------------------


def eval_one(inst: Dict[str, Any], table_md: str, ds_cfg: Dict[str, str],
             temperature: float) -> Dict[str, Any]:
    task = inst.get("task") or ""
    prompt = build_prompt(task, table_md)
    raw, err = llm_extract(prompt, ds_cfg, temperature=temperature)
    pred_points: List[Tuple[str, Any]] = []
    if raw is not None:
        pred_points = parse_llm_output(raw)
    gt_points = parse_gt_points(inst.get("ground_truth") or "")
    pr = rms_pr(pred_points, gt_points, theta=0.0)
    return {
        "task_id": inst.get("task_id"), "task_type": "fact",
        "task_num": inst.get("task_num"), "company": inst.get("company") or inst.get("company_code") or "",
        "task": task[:120], "status": err or ("ok" if pred_points else "no_parse"),
        "n_items": len(gt_points) // 2 if gt_points else 0,  # 行数 ≈ 点数/2（两列）
        "n_pred": pr["n_pred"], "n_gt": pr["n_gt"], "n_hit": pr["n_hit"],
        "p": pr["p"], "r": pr["r"], "f1": pr["f1"],
        "raw_head": (raw or "")[:200],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="FinAR-Bench Task1 信息抽取评测（官方 RMS P/R 口径）")
    ap.add_argument("--split", default="dev", choices=["dev", "test", "both"])
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 家公司")
    ap.add_argument("--max-workers", type=int, default=8, help="并发 LLM 调用数")
    ap.add_argument("--theta", type=float, default=0.0, help="数值相对误差阈值（默认 0）")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    companies: List[Dict[str, Any]] = []
    split_names: List[str] = []
    if args.split in ("dev", "both"):
        companies += load_finar(FINAR_DEV)
        split_names.append("dev")
    if args.split in ("test", "both"):
        companies += load_finar(FINAR_TEST)
        split_names.append("test")
    if args.limit:
        companies = companies[: args.limit]

    ds_cfg = get_deepseek_config()
    qa = load_config()["qa_eval"]
    temperature = float(qa.get("deepseek_temperature", 0.0))

    tasks: List[Tuple[Dict[str, Any], str]] = []
    for comp in companies:
        table_md = comp.get("table") or ""
        for inst in comp.get("instances", []):
            if inst.get("task_type") == "fact":
                tasks.append((inst, table_md))

    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
        futs = {ex.submit(eval_one, inst, md, ds_cfg, temperature): i for i, (inst, md) in enumerate(tasks)}
        done = 0
        for fut in as_completed(futs):
            results.append(fut.result())
            done += 1
            if done % 20 == 0 or done == len(tasks):
                print(f"[{done}/{len(tasks)}] 任务完成", flush=True)

    # 汇总：总体 + 按规模（task_num）分组
    summary = {
        "generated_at": timestamp_str(), "split": args.split, "companies": len(companies),
        "tasks": len(results), "theta": args.theta,
        "item_pr": aggregate_pr(results),
        "item_pr_by_size": {
            str(sz): aggregate_pr([r for r in results if r["task_num"] == sz])
            for sz in sorted({r["task_num"] for r in results if r.get("task_num") is not None})},
        "status": {s: sum(1 for r in results if r["status"] == s) for s in sorted({r["status"] for r in results})},
    }
    report = {"meta": {"module": "finar-extract", "note": "FinAR-Bench Task1 信息抽取评测："
                        "LLM 从 GT 报表抽取指定科目 2022/2023 → markdown 表 → 官方修改版 "
                        "RMS P/R（θ=args.theta，τ=1，匈牙利分配）"},
              "summary": summary, "per_task": results}
    out = Path(args.out) if args.out else out_path("finar_dir", f"extract-{args.split}-{timestamp_str()}.json")
    write_json_report(out, report)

    ip = summary["item_pr"]
    print("\n=== FinAR-Bench Task1 抽取评测汇总 ===")
    print(f"  任务数={summary['tasks']} itemP/R/F1(θ={args.theta})="
          f"{ip['p']:.4f}/{ip['r']:.4f}/{ip['f1']:.4f}")
    for sz, pr in summary["item_pr_by_size"].items():
        print(f"    size={sz:>2}: P={pr['p']:.4f} R={pr['r']:.4f} (n_pred={pr['n_pred']})")
    print(f"  状态分布：{summary['status']}")
    print(f"  报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
