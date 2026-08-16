"""迁移 knowledge_base_qwen3 归属 test-eval -> 18。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    r = c.post("/knowledge_base_qwen3/_update_by_query", json={
        "query": {"term": {"userId": "test-eval"}},
        "script": {"lang": "painless", "source": "ctx._source.userId = '18'"},
        "conflicts": "proceed",
        "timeout": "15m",
    }, timeout=900)
    print("status:", r.status_code)
    print(r.text[:400] if r.status_code != 200 else f"updated={r.json().get('updated')}")
