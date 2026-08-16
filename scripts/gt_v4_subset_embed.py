"""GT-only 子集 v4 向量化：从 knowledge_base_bgem3 读 GT chunks 文本 → DashScope v4 embed → 写 knowledge_base_v4eval。

用于严格 A/B 对照（同语料 GT-only：v4 2048 vs bge-m3 1024）。
"""
import json
import sys
import time

import httpx

sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

DASHSCOPE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings"
API_KEY = "sk-ws-H.EEPRLED.OdyW.MEUCIQDX4jMkNbQ54VpUbAAJdH3iqQnzJ48yaMJxJF9uIALxvQIgL-GNCuSfk8Ga8Z5WXXa6wRRPye7hyD3jUBTs6UT6uIc"
SRC_INDEX = "knowledge_base_bgem3"
DST_INDEX = "knowledge_base_v4eval"
MAX_CHARS = 6000


def embedding_text(doc: dict) -> str:
    if doc.get("blockType") == "table" and doc.get("tableMarkdown"):
        text = doc["tableMarkdown"]
    else:
        text = doc.get("textContent") or ""
    return text[:MAX_CHARS]


def main() -> None:
    with es_client() as c:
        # 1) 读 GT chunks（bgem3 索引，含全部 10 家 GT）
        all_docs = []
        after = None
        while True:
            body = {
                "query": {"match_all": {}},
                "size": 5000,
                "_source": ["fileMd5", "chunkId", "textContent", "tableMarkdown", "blockType",
                            "headingPath", "pageNo", "parentChunkId"],
                "sort": [{"fileMd5": "asc"}, {"chunkId": "asc"}],
            }
            if after:
                body["search_after"] = after
            r = c.post(f"/{SRC_INDEX}/_search", json=body)
            hits = r.json()["hits"]["hits"]
            if not hits:
                break
            all_docs.extend(hits)
            after = hits[-1]["sort"]
            if len(hits) < 5000:
                break
        print(f"读取 {SRC_INDEX} chunks: {len(all_docs)}")

        # 2) DashScope embed（10/批，指数退避）
        texts = [embedding_text(h["_source"]) for h in all_docs]
        batches = [texts[i:i + 10] for i in range(0, len(texts), 10)]
        vectors: list = [None] * len(texts)
        failed = 0
        for bi, batch in enumerate(batches, 1):
            for attempt in range(6):
                try:
                    r = httpx.post(DASHSCOPE_URL, headers={"Authorization": f"Bearer {API_KEY}"},
                                   json={"model": "text-embedding-v4", "input": batch, "dimension": 2048,
                                         "encoding_format": "float"}, timeout=120)
                    if r.status_code == 200:
                        data = r.json()["data"]
                        base = (bi - 1) * 10
                        for j, item in enumerate(data):
                            vectors[base + j] = item["embedding"]
                        break
                    elif r.status_code == 429:
                        time.sleep(2 * (2 ** attempt))
                    else:
                        print(f"batch {bi} err {r.status_code}: {r.text[:80]}")
                        failed += 1
                        break
                except Exception as exc:  # noqa: BLE001
                    time.sleep(2 * (2 ** attempt))
            else:
                failed += 1
            if bi % 50 == 0:
                print(f"  embed {bi}/{len(batches)} 批")
        print(f"embed 完成: {sum(1 for v in vectors if v)}/{len(vectors)} 成功, 失败批 {failed}")

        # 3) bulk 写入 v4eval（id=fileMd5:chunkId；userId=18）
        ops = []
        for h, vec in zip(all_docs, vectors):
            if vec is None:
                continue
            s = h["_source"]
            doc = {
                "fileMd5": s["fileMd5"], "chunkId": s["chunkId"],
                "textContent": s.get("textContent") or "", "vector": vec,
                "modelVersion": "text-embedding-v4", "userId": "18", "orgTag": "eval",
                "isPublic": False, "blockType": s.get("blockType") or "paragraph",
                "headingPath": s.get("headingPath") or "", "pageNo": s.get("pageNo") or 1,
                "tableMarkdown": s.get("tableMarkdown") or "",
                "parentChunkId": s.get("parentChunkId"),
            }
            ops.append(json.dumps({"index": {"_index": DST_INDEX, "_id": f"{s['fileMd5']}:{s['chunkId']}"}}))
            ops.append(json.dumps(doc))
        n = 0
        for i in range(0, len(ops), 1000):
            chunk = "\n".join(ops[i:i + 1000]) + "\n"
            r = c.post(f"/_bulk", content=chunk, headers={"Content-Type": "application/x-ndjson"})
            if r.status_code == 200:
                resp = r.json()
                n += sum(1 for item in resp["items"] if "index" in item and item["index"].get("status") == 201)
            else:
                print("bulk err:", r.status_code, r.text[:200])
        print(f"写入 {DST_INDEX}: {n} docs")
        cnt = c.post(f"/{DST_INDEX}/_count", json={"query": {"match_all": {}}}).json().get("count")
        print(f"{DST_INDEX} 总数: {cnt}")


if __name__ == "__main__":
    main()
