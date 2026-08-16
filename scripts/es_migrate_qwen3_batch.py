"""按 fileMd5 分批迁移 knowledge_base_qwen3 归属（避免 28 万单次 update_by_query 超时）。"""
import sys

sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

INDEX = "knowledge_base_qwen3"

with es_client() as c:
    # 1. 列出所有 test-eval 的 fileMd5
    r = c.post(f"/{INDEX}/_search", json={
        "size": 0,
        "query": {"term": {"userId": "test-eval"}},
        "aggs": {"md5s": {"terms": {"field": "fileMd5", "size": 100}}}})
    buckets = r.json()["aggregations"]["md5s"]["buckets"]
    print(f"待迁移文件数: {len(buckets)}")
    total = 0
    for i, b in enumerate(buckets, 1):
        md5 = b["key"]
        r2 = c.post(f"/{INDEX}/_update_by_query", json={
            "query": {"bool": {"must": [
                {"term": {"userId": "test-eval"}},
                {"term": {"fileMd5": md5}}]}},
            "script": {"lang": "painless", "source": "ctx._source.userId = '18'"},
            "conflicts": "proceed",
        }, timeout=300)
        if r2.status_code == 200:
            updated = r2.json().get("updated", 0)
            total += updated
            print(f"[{i}/{len(buckets)}] {md5[:12]} updated={updated}")
        else:
            print(f"[{i}/{len(buckets)}] {md5[:12]} FAIL {r2.status_code} {r2.text[:100]}")
    print(f"迁移完成，总计 updated={total}")
    # 验证
    r3 = c.post(f"/{INDEX}/_search", json={"size": 0,
        "query": {"term": {"userId": "test-eval"}}})
    print("剩余 test-eval docs:", r3.json()["hits"]["total"]["value"])
