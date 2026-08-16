"""对比旧 knowledge_base 与 knowledge_base_v2 各 fileMd5 文档数差异。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    def counts(index):
        r = c.post(f"/{index}/_search", json={"size": 0, "aggs": {"by_md5": {"terms": {"field": "fileMd5", "size": 100}}}})
        return {b["key"]: b["doc_count"] for b in r.json()["aggregations"]["by_md5"]["buckets"]}

    old = counts("knowledge_base")
    new = counts("knowledge_base_v2")
    print(f"old={len(old)} files, new={len(new)} files")
    diffs = []
    for md5, n in old.items():
        m = new.get(md5, 0)
        if m != n:
            diffs.append((md5[:16], n, m, n - m))
    for d in sorted(diffs, key=lambda x: -abs(x[3])):
        print(f"  {d[0]}  old={d[1]}  v2={d[2]}  diff={d[3]}")
    if not diffs:
        print("  无差异")
    # v2 独有
    only_new = set(new) - set(old)
    print("v2 独有文件:", len(only_new))
