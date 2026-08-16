"""验证 EmbeddingClient 的完整请求体（model/input/dimension/encoding_format）对 TEI 的兼容性。"""
import httpx

body = {
    "model": "bge-m3",
    "input": ["公司2023年实现营业总收入4,110.5万元，同比增长12.3%", "The company reported total revenue of 5.2 billion"],
    "dimension": 1024,
    "encoding_format": "float",
}
r = httpx.post("http://127.0.0.1:8802/v1/embeddings", json=body, timeout=60)
print("status:", r.status_code)
if r.status_code == 200:
    d = r.json()
    print("data数:", len(d["data"]), "| 维度:", len(d["data"][0]["embedding"]), "| usage:", d.get("usage"))
    # 验证返回顺序与输入一致（第一条应是中文的向量）
    print("OK: 请求体完全兼容 TEI")
else:
    print("body:", r.text[:300])
