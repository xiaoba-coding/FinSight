"""实验：bge-m3 全量下，失败 query 的目标表格在 KNN 深排（k=2000）中排第几？

若目标表格在深排内 → 扩大 recallK 可修复；若完全不在 → 向量质量问题，回退 v4。
"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

# 诊断中失败 query 的目标公司（600225.SH 的 GT md5 未知，用 query 向量 + 全量 KNN 看 GT 表格排名）
QUERY = "获取公司合并财务报表中2022 2023的经营活动现金流量净额，货币资金合计，短期借款，交易性金融资产合计，净利润，营业成本，应收账款，资产总计，股东权益合计，营业收入，营业总成本，"

with es_client() as c:
    # query 向量：用 TEI bge-m3（生产同款）
    import httpx
    r = httpx.post("http://127.0.0.1:8802/v1/embeddings",
                   json={"model": "bge-m3", "input": [QUERY], "encoding_format": "float"}, timeout=60)
    qv = r.json()["data"][0]["embedding"]

    # KNN 深排 2000（带权限 filter userId=18）
    body = {
        "knn": {"field": "vector", "query_vector": qv, "k": 2000, "num_candidates": 2000,
                "filter": {"term": {"userId": "18"}}},
        "size": 2000, "_source": ["fileMd5", "chunkId", "blockType"],
    }
    r2 = c.post("/knowledge_base/_search", json=body)
    hits = r2.json()["hits"]["hits"]
    print("KNN deep results:", len(hits))

    # GT 10 家 md5（600225.SH 的 GT md5 需要确认；先看全部 GT 表格排位）
    gt_tables = [h for h in hits if h["_source"].get("blockType") == "table"]
    print("table blocks in top2000:", len(gt_tables))

    # 检查各排位的 fileMd5 分布（前 50）
    from collections import Counter
    top50 = Counter(h["_source"]["fileMd5"] for h in hits[:50])
    print("top50 fileMd5:", {k[:8]: v for k, v in top50.most_common(10)})

    # GT md5 列表（来自 gt_ingest 的 10 个文件）
    gt_md5 = ["51baea78b577e2f7214912438bc76e75", "fa4b4cd41e151f5205b9f911fe11c042",
              "1d39418b6ed441a8cbf5bba096e62c6a", "c94931586068d0f1699433ba073a72dc",
              "b56ad8c611c59ad0455bdcbfd580a666", "ff32edfe0c19a6adaab5277a242ef323",
              "f35c832672c1c1a55e83c53c84f6cadc", "ccf9e0b522e0900e56fdb45795a657d2",
              "51baaec6a2f7b51075f7d75ae48e2a38", "8e9183efd1720df87e39767b8d880462"]
    for i, h in enumerate(hits):
        md5 = h["_source"]["fileMd5"]
        if md5 in gt_md5 and h["_source"].get("blockType") == "table":
            if i < 60:
                print(f"  rank {i+1}: GT table {md5[:8]} chunk {h['_source']['chunkId']} score {h['_score']:.4f}")
            else:
                print(f"  rank {i+1}: GT table {md5[:8]} (beyond 60)")
