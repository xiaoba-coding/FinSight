"""验证英文 10-K 检索（归属迁移后）。"""
import httpx

base = "http://localhost:8081"
login = httpx.post(base + "/api/v1/users/login",
                   json={"username": "finsight_test", "password": "Test123456"}).json()
tok = login["data"]["token"]
h = {"Authorization": "Bearer " + tok}

for q in ["total revenue 2024", "net income apple", "gross profit margin", "revenue growth"]:
    r = httpx.get(base + "/api/v1/search/hybrid", headers=h,
                  params={"query": q, "topK": 2, "rerankEnabled": "false"}, timeout=60)
    items = (r.json().get("data") or r.json().get("results") or [])
    if isinstance(items, list) and items:
        t = items[0]
        txt = str(t.get("textContent"))[:40].replace("\n", " ")
        print(f"[{q}] -> {txt!r} type={t.get('blockType')} page={t.get('pageNo')} md5={str(t.get('fileMd5'))[:8]}")
    else:
        print(f"[{q}] -> 0 hits")
