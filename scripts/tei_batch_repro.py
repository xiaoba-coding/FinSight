"""模拟 EmbeddingClient：8 条长表格文本 + 完整请求体，观察 TEI 返回。"""
import httpx, json, sys

sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

# 取真实 GT 表格块文本
with es_client() as c:
    r = c.post("/knowledge_base/_search", json={
        "query": {"bool": {"must": [
            {"term": {"fileMd5": "51baea78b577e2f7214912438bc76e75"}},
            {"term": {"blockType": "table"}}]}},
        "size": 15, "_source": ["tableMarkdown"]})
    texts = [h["_source"].get("tableMarkdown") or "" for h in r.json()["hits"]["hits"]]
print("tables fetched:", len(texts), "| lens:", [len(t) for t in texts])

batch = texts[:8]
body = {"model": "bge-m3", "input": batch, "dimension": 1024, "encoding_format": "float"}
resp = httpx.post("http://127.0.0.1:8802/v1/embeddings",
                  headers={"Authorization": "Bearer sk-ws-H.EEPRLED.OdyW.test",
                           "Content-Type": "application/json"},
                  json=body, timeout=120)
print("status:", resp.status_code)
print("body head:", resp.text[:400])
