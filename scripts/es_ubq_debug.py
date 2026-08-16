"""显示 update_by_query 400 错误详情。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    r = c.post("/knowledge_base_v2/_update_by_query", json={
        "query": {"term": {"userId": "test-eval"}},
        "script": {"lang": "painless", "source": "ctx._source.userId = '18'"},
        "conflicts": "proceed",
        "timeout": "15m",
    }, timeout=900)
    print("status:", r.status_code)
    print(r.text[:600])
