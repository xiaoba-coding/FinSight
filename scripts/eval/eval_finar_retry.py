# -*- coding: utf-8 -*-
"""补跑 eval_finar_extract 失败任务（API 网络错误重试），合并报告（eval_finar_retry.py）

用法：python eval_finar_retry.py <原报告路径>
输出：<原报告目录>/extract-<split>-retry-<ts>.json（失败任务替换为重试结果）
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_finar_extract import (FINAR_DEV, FINAR_TEST, eval_one, load_finar)  # noqa: E402
from common import get_deepseek_config, load_config, timestamp_str, write_json_report  # noqa: E402


def main() -> int:
    rep = Path(sys.argv[1] if len(sys.argv) > 1 else "")
    if not rep.exists():
        print("用法: python _retry_extract.py <原报告路径>")
        return 1
    data = json.load(open(rep, encoding="utf-8"))
    split = data["summary"]["split"]
    src = FINAR_DEV if split == "dev" else FINAR_TEST
    if split == "both":
        src = None
        print("both 不支持补跑，请按 dev/test 分别补跑")
        return 1

    failed = [t for t in data["per_task"] if t["status"] != "ok"]
    print(f"失败任务数：{len(failed)}")
    if not failed:
        print("无需补跑")
        return 0

    # 重建 task_id → (inst, table_md)
    index = {}
    for comp in load_finar(src):
        md = comp.get("table") or ""
        for inst in comp.get("instances", []):
            if inst.get("task_type") == "fact":
                index[inst["task_id"]] = (inst, md)

    ds_cfg = get_deepseek_config()
    qa = load_config()["qa_eval"]
    temperature = float(qa.get("deepseek_temperature", 0.0))

    ok_cnt = 0
    for t in failed:
        tid = t["task_id"]
        inst, md = index[tid]
        # 带重试（最多 3 次，指数退避）
        rec = None
        for attempt in range(3):
            rec = eval_one(inst, md, ds_cfg, temperature)
            if rec["status"] == "ok":
                break
            time.sleep(2 * (attempt + 1))
        if rec["status"] == "ok":
            ok_cnt += 1
            print(f"  重试成功 {tid} ({rec['n_pred']} 点)")
        else:
            print(f"  仍失败 {tid}: {rec['status']}")
        for k in ("task_id", "task_type", "task_num", "company", "task"):
            t[k] = rec[k]
        for k in ("n_items", "n_pred", "n_gt", "n_hit", "p", "r", "f1", "raw_head", "status"):
            t[k] = rec[k]

    # 重算汇总
    from rms_eval import aggregate_pr
    results = data["per_task"]
    summary = data["summary"]
    summary["item_pr"] = aggregate_pr(results)
    summary["item_pr_by_size"] = {
        str(sz): aggregate_pr([r for r in results if r["task_num"] == sz])
        for sz in sorted({r["task_num"] for r in results if r.get("task_num") is not None})}
    summary["status"] = {s: sum(1 for r in results if r["status"] == s) for s in sorted({r["status"] for r in results})}
    summary["retry"] = {"failed_before": len(failed), "recovered": ok_cnt}

    out = rep.with_name(f"extract-{split}-retry-{timestamp_str()}.json")
    write_json_report(out, data)
    ip = summary["item_pr"]
    print(f"\n补跑后：P={ip['p']:.4f} R={ip['r']:.4f} F1={ip['f1']:.4f} "
          f"(恢复 {ok_cnt}/{len(failed)} 个失败任务)")
    print(f"报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
