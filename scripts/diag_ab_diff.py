"""对比 v4 全量 vs bge-m3 全量：找 v4 命中但 bge-m3 未命中的 query，分析原因。"""
import json

v4 = json.load(open("docs/eval/retrieval/report-v4-baseline.json", encoding="utf-8"))
bg = json.load(open("docs/eval/retrieval/report-bgem3-prod.json", encoding="utf-8"))

v4map = {q["task_id"]: q for q in v4["per_query"]}
bgmap = {q["task_id"]: q for q in bg["per_query"]}

print("=== v4 命中但 bge-m3 未命中（rerank 路）===")
cnt = 0
for tid, q in v4map.items():
    b = bgmap.get(tid, {})
    v4_hit = q["paths"]["rerank_True"].get("first_hit_rank") is not None
    bg_hit = b.get("paths", {}).get("rerank_True", {}).get("first_hit_rank") is not None
    if v4_hit and not bg_hit:
        cnt += 1
        if cnt <= 8:
            print(f"\n[{tid}] {q['task_type']} {q['company_code']}")
            print("  query:", q["query"][:90])
            print("  gold values:", q["gold"]["values"][:5], "names:", q["gold"]["names"][:2])
            print("  v4 top:", [(d["rank"], d.get("fileMd5", "")[:10], d.get("blockType"), d.get("hit")) for d in q["paths"]["rerank_True"].get("hits_detail", [])[:5]])
            print("  bg top:", [(d["rank"], d.get("fileMd5", "")[:10], d.get("blockType"), d.get("hit")) for d in b["paths"]["rerank_True"].get("hits_detail", [])[:5]])
print("\n总计 v4 命中 bg 未命中:", cnt)
