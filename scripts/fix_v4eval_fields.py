"""v4eval 修复：isPublic 字段重命名为 public（Jackson 属性名兼容）。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    r = c.post("/knowledge_base_v4eval/_update_by_query", json={
        "query": {"exists": {"field": "isPublic"}},
        "script": {"lang": "painless",
                   "source": "ctx._source.public = ctx._source.isPublic; ctx._source.remove('isPublic');"},
        "conflicts": "proceed"}, timeout=300)
    print("rename:", r.status_code, r.json().get("updated"))
    r2 = c.post("/knowledge_base_v4eval/_search", json={"size": 1, "_source": ["public", "isPublic", "parentChunkId"]})
    print("sample:", r2.json()["hits"]["hits"][0]["_source"])
