"""检查 GT chunk 字段实际内容。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    q = {"query": {"term": {"fileMd5": "51baea78b577e2f7214912438bc76e75"}}, "size": 5,
         "_source": ["textContent", "tableMarkdown", "blockType", "headingPath"]}
    r = c.post("/knowledge_base/_search", json=q)
    for h in r.json()["hits"]["hits"]:
        s = h["_source"]
        tc = (s.get("textContent") or "")[:120]
        tm = (s.get("tableMarkdown") or "")[:120]
        print(f"[{s.get('blockType')}] text={len(s.get('textContent') or '')} | md={len(s.get('tableMarkdown') or '')}")
        print("   text:", repr(tc))
        print("   md:  ", repr(tm))
