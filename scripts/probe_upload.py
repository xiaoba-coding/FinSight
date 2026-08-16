"""探测百炼文件上传端点与 Batch 接口可用性。"""
import json
from pathlib import Path

import httpx

API_KEY = "sk-ws-H.EEPRLED.OdyW.MEUCIQDX4jMkNbQ54VpUbAAJdH3iqQnzJ48yaMJxJF9uIALxvQIgL-GNCuSfk8Ga8Z5WXXa6wRRPye7hyD3jUBTs6UT6uIc"
H = {"Authorization": f"Bearer {API_KEY}"}

# 小 JSONL
jsonl = Path(r"E:\ai_test\PaiSmart-main\scripts\probe.jsonl")
lines = []
for i in range(5):
    lines.append({"custom_id": str(i), "method": "POST", "url": "/v1/embeddings",
                  "body": {"model": "text-embedding-v4", "input": f"测试文本 {i}", "dimension": 2048}})
jsonl.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines), encoding="utf-8")

candidates = [
    "https://dashscope.aliyuncs.com/compatible-mode/v1/files",
    "https://dashscope.aliyuncs.com/api/v1/files",
    "https://dashscope.aliyuncs.com/api/v1/uploads",
]
with httpx.Client(timeout=60) as c:
    for url in candidates:
        with open(jsonl, "rb") as f:
            r = c.post(url, headers=H, files=[("file", (jsonl.name, f, "application/jsonl")),
                                              ("purpose", (None, "batch"))])
        print(f"{url} -> {r.status_code} {r.text[:200]}")
