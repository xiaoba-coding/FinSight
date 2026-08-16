"""校准 TEI 单请求 tokens 上限：6000 字符中文长文本 × N 条。"""
import httpx

long_text = "公司报告期内实现营业收入增长，主营业务稳步发展，各项经营指标保持稳定。" * 200  # ~3400字
print("text chars:", len(long_text))

for n in [1, 2, 4, 8]:
    batch = [long_text] * n
    r = httpx.post("http://127.0.0.1:8802/v1/embeddings",
                   json={"model": "bge-m3", "input": batch, "dimension": 1024, "encoding_format": "float"},
                   timeout=120)
    print(f"n={n}: status={r.status_code}", r.text[:120] if r.status_code != 200 else f"tokens={r.json().get('usage')}")
