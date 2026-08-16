"""对比 GT 与年报 chunk 结构。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

with es_client() as c:
    # 找一份年报文件
    r = c.post("/knowledge_base/_search", json={
        "query": {"bool": {"must_not": [{"term": {"userId": "test-eval"}}]}},
        "size": 1, "_source": ["fileMd5", "fileName"]})
    print("sample annual report:", r.json()["hits"]["hits"][0]["_source"])
    md5 = r.json()["hits"]["hits"][0]["_source"]["fileMd5"]

    r2 = c.post("/knowledge_base/_search", json={
        "query": {"term": {"fileMd5": md5}}, "size": 200,
        "_source": ["textContent", "tableMarkdown", "blockType", "headingPath"]})
    hits = r2.json()["hits"]["hits"]
    lens = [len((h["_source"].get("tableMarkdown") or "") or (h["_source"].get("textContent") or "")) for h in hits]
    lens.sort()
    n = len(lens)
    print(f"年报 chunks={n}  max={max(lens)} p90={lens[int(n*0.9)]} median={lens[n//2]}")
    tbl = [h for h in hits if h["_source"].get("blockType") == "table"]
    print("table blocks:", len(tbl))
    if tbl:
        md = tbl[0]["_source"].get("tableMarkdown") or ""
        print("sample table markdown len:", len(md))
        print("   head:", repr(md[:150]))
