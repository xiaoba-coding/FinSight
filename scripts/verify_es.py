"""ES 全量检索验证 + rerank 新旧对比（M2 联调）。"""
import httpx

base = "http://localhost:8081"
login = httpx.post(base + "/api/v1/users/login",
                   json={"username": "finsight_test", "password": "Test123456"}).json()
tok = login["data"]["token"]
h = {"Authorization": "Bearer " + tok}

queries = ["营业总收入", "2023年净利润同比增长", "归属于母公司股东的净利润",
           "应收账款", "经营活动产生的现金流量净额", "资产负债率", "上海建科 营业成本"]

print("=== ES 全量检索（rerank 开启）===")
for q in queries:
    r = httpx.get(base + "/api/v1/search/hybrid", headers=h,
                  params={"query": q, "topK": 1, "rerankEnabled": "true"}, timeout=120)
    items = (r.json().get("data") or r.json().get("results") or [])
    if isinstance(items, list) and items:
        t = items[0]
        txt = str(t.get("textContent"))[:36].replace("\n", " ")
        print(f"[{q}] -> {txt!r} score={round(t.get('score') or 0,3)} "
              f"rerank={round(t.get('rerankScore') or 0,3)} page={t.get('pageNo')} type={t.get('blockType')}")
    else:
        print(f"[{q}] -> 0 hits")

print("\n=== rerank 开关对比（top3 是否一致）===")
for q in ["2023年净利润同比增长", "资产负债率"]:
    r_on = httpx.get(base + "/api/v1/search/hybrid", headers=h,
                     params={"query": q, "topK": 3, "rerankEnabled": "true"}, timeout=120)
    r_off = httpx.get(base + "/api/v1/search/hybrid", headers=h,
                      params={"query": q, "topK": 3, "rerankEnabled": "false"}, timeout=120)
    on = [(x.get("fileMd5", "")[:8], x.get("chunkId")) for x in (r_on.json().get("data") or r_on.json().get("results") or [])]
    off = [(x.get("fileMd5", "")[:8], x.get("chunkId")) for x in (r_off.json().get("data") or r_off.json().get("results") or [])]
    print(f"[{q}] rerank_on={on}")
    print(f"          rerank_off={off}  {'(一致)' if on == off else '(有差异-精排生效)'}")
