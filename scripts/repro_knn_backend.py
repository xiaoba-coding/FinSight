"""模拟后端完整 KNN 请求（含 filter + size=150），检查 ES 响应。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    # 取一个文档向量做 query
    r = c.post("/knowledge_base_v4eval/_search", json={"size": 1, "_source": ["vector"]})
    vec = r.json()["hits"]["hits"][0]["_source"]["vector"]
    body = {
        "knn": {"field": "vector", "query_vector": vec, "k": 150, "num_candidates": 150,
                "filter": {"bool": {"should": [
                    {"term": {"userId": "18"}},
                    {"term": {"isPublic": True}},
                    {"bool": {"should": [{"term": {"orgTag": "DEFAULT"}}]}}]}}},
        "query": {"bool": {"filter": {"bool": {"should": [
            {"term": {"userId": "18"}},
            {"term": {"isPublic": True}},
            {"bool": {"should": [{"term": {"orgTag": "DEFAULT"}}]}}]}}}},
        "size": 150,
    }
    r2 = c.post("/knowledge_base_v4eval/_search", json=body)
    print("status:", r2.status_code)
    d = r2.json()
    print("hits:", len(d.get("hits", {}).get("hits", [])))
    print("total:", d.get("hits", {}).get("total"))
    print("keys:", list(d.keys()))
    if d.get("_shards"):
        print("_shards:", d["_shards"])
