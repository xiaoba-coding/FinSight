"""vLLM Qwen3-Embedding-0.6B 冒烟：health + embeddings + 语义正确性 + 吞吐。"""
import math
import time

import httpx

BASE = "http://127.0.0.1:8803"


def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def main() -> None:
    # health
    r = httpx.get(f"{BASE}/health", timeout=30)
    print("health:", r.status_code)
    if r.status_code != 200:
        print(r.text[:200])
        return

    # 冒烟 embedding
    texts = ["2023年公司实现营业总收入4,110.5万元，同比增长12.3%",
             "The company reported total revenue of 5.2 billion",
             "资产负债表显示公司总资产为8.9亿元，负债总额3.2亿元",
             "央行宣布下调存款准备金率0.5个百分点",
             "公司营业收入同比大幅增长，业绩表现良好"]
    r = httpx.post(f"{BASE}/v1/embeddings", json={"model": "qwen3-embedding", "input": texts}, timeout=120)
    d = r.json()
    vs = [x["embedding"] for x in d.get("data", [])]
    print("embeddings:", r.status_code, "| data:", len(vs), "| dim:", len(vs[0]) if vs else 0)
    if vs:
        print("相似度: 中英营收对齐=%.3f 中中同义=%.3f 中宏无关=%.3f" % (
            cos(vs[0], vs[1]), cos(vs[0], vs[4]), cos(vs[0], vs[3])))

    # 吞吐（模拟真实 chunk：64 条长文本）
    long_text = ("| 项目 | 2023年12月31日 | 2022年12月31日 |\n"
                 "|---|---|---|\n"
                 "| 货币资金 | 7,594,674,277.65 | 6,507,918,683.43 |\n"
                 "| 资产总计 | 19,426,789,175.11 | 19,411,127,618.88 |\n") * 5
    batch = [long_text] * 64
    t0 = time.time()
    r2 = httpx.post(f"{BASE}/v1/embeddings", json={"model": "qwen3-embedding", "input": batch}, timeout=180)
    el = time.time() - t0
    n = len(r2.json().get("data", []))
    print(f"吞吐: {n} 条 / {el:.2f}s = {n/el:.1f} 条/秒 ({n*60/el:.0f} 条/分钟)")


if __name__ == "__main__":
    main()
