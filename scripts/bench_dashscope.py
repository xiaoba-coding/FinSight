"""实测 DashScope text-embedding-v4 吞吐（10条/批，模拟真实 chunk 长度）。"""
import time
import httpx

API_KEY = "sk-ws-H.EEPRLED.OdyW.MEUCIQDX4jMkNbQ54VpUbAAJdH3iqQnzJ48yaMJxJF9uIALxvQIgL-GNCuSfk8Ga8Z5WXXa6wRRPye7hyD3jUBTs6UT6uIc"
URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings"

# 模拟真实 chunk：表格 markdown（~800-1600字符）
table_text = ("| 项目 | 2023年12月31日 | 2022年12月31日 |\n"
              "|---|---|---|\n"
              "| 货币资金 | 7,594,674,277.65 | 6,507,918,683.43 |\n"
              "| 交易性金融资产 | 23,903,069.38 | 23,628,420.42 |\n"
              "| 应收账款 | 664,112,018.83 | 734,676,881.10 |\n"
              "| 存货 | 9,245,562,769.19 | 10,671,491,149.83 |\n"
              "| 固定资产 | 15,886,911,616.99 | 16,908,129,451.52 |\n"
              "| 资产总计 | 19,426,789,175.11 | 19,411,127,618.88 |\n") * 4  # ~1200字符

print("chunk 长度:", len(table_text), "字符")

for batch in [10]:
    texts = [table_text] * batch
    # 预热 1 批
    r = httpx.post(URL, headers={"Authorization": f"Bearer {API_KEY}"},
                   json={"model": "text-embedding-v4", "input": texts[:2], "dimension": 2048,
                         "encoding_format": "float"}, timeout=60)
    print("预热:", r.status_code)
    # 测 10 批
    n_batch = 10
    t0 = time.time()
    ok = 0
    for i in range(n_batch):
        for attempt in range(6):
            r = httpx.post(URL, headers={"Authorization": f"Bearer {API_KEY}"},
                           json={"model": "text-embedding-v4", "input": texts, "dimension": 2048,
                                 "encoding_format": "float"}, timeout=60)
            if r.status_code == 200:
                ok += 1
                break
            elif r.status_code == 429:
                time.sleep(2 * (2 ** attempt))
            else:
                print(f"  batch {i} err {r.status_code}: {r.text[:80]}")
                break
    elapsed = time.time() - t0
    total = ok * batch
    print(f"DashScope 吞吐: {total} 条 / {elapsed:.1f}s = {total/elapsed:.1f} 条/秒 ({total*60/elapsed:.0f} 条/分钟)")
    print(f"token 吞吐估算: ~{total/elapsed*400:.0f} token/秒 (按平均400 token/条)")
