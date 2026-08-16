"""DashScope Batch API 冒烟测试：text-embedding-v4 异步批量向量化。

流程：上传 JSONL（每条一个 embedding 请求）→ 创建 batch → 轮询 → 下载结果。
目的：测批量模式吞吐，预测全量 28.3 万 chunks 重建耗时。
"""
import json
import time
import uuid
from pathlib import Path

import httpx

BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
API_KEY = "sk-ws-H.EEPRLED.OdyW.MEUCIQDX4jMkNbQ54VpUbAAJdH3iqQnzJ48yaMJxJF9uIALxvQIgL-GNCuSfk8Ga8Z5WXXa6wRRPye7hyD3jUBTs6UT6uIc"
H = {"Authorization": f"Bearer {API_KEY}"}

# 模拟真实 chunk（中英混合，表格 markdown）
table_zh = ("| 项目 | 2023年12月31日 | 2022年12月31日 |\n"
            "|---|---|---|\n"
            "| 货币资金 | 7,594,674,277.65 | 6,507,918,683.43 |\n"
            "| 应收账款 | 664,112,018.83 | 734,676,881.10 |\n"
            "| 资产总计 | 19,426,789,175.11 | 19,411,127,618.88 |\n") * 3
table_en = ("| Item | 2023 | 2022 |\n|---|---|---|\n"
            "| Total revenue | 4,110.5 | 3,659.8 |\n"
            "| Net income | 812.3 | 695.1 |\n"
            "| Total assets | 8,923.4 | 8,102.7 |\n") * 3


def build_jsonl(n: int, out: Path) -> int:
    texts = []
    for i in range(n):
        texts.append(table_zh if i % 2 == 0 else table_en)
    with open(out, "w", encoding="utf-8") as f:
        for i, t in enumerate(texts):
            req = {"custom_id": f"chunk-{i}", "method": "POST", "url": "/v1/embeddings",
                   "body": {"model": "text-embedding-v4", "input": t, "dimension": 2048,
                            "encoding_format": "float"}}
            f.write(json.dumps(req, ensure_ascii=False) + "\n")
    return len(texts)


def upload_file(c: httpx.Client, path: Path) -> str:
    with open(path, "rb") as f:
        r = c.post(f"{BASE}/files", headers=H,
                   files=[("file", (path.name, f, "application/jsonl")),
                          ("purpose", (None, "batch"))], timeout=120)
    print("upload:", r.status_code, r.text[:200])
    return r.json()["id"]


def create_batch(c: httpx.Client, file_id: str) -> str:
    r = c.post(f"{BASE}/batches", headers=H,
               json={"input_file_id": file_id, "endpoint": "/v1/embeddings",
                     "completion_window": "24h"}, timeout=60)
    print("create batch:", r.status_code, r.text[:300])
    return r.json()["id"]


def main() -> None:
    n = 200  # 冒烟条数
    jsonl = Path(r"E:\ai_test\PaiSmart-main\scripts\batch_smoke.jsonl")
    build_jsonl(n, jsonl)
    print(f"JSONL 生成: {n} 条, {jsonl.stat().st_size/1024:.0f}KB")

    with httpx.Client() as c:
        fid = upload_file(c, jsonl)
        bid = create_batch(c, fid)
        t0 = time.time()
        status = ""
        while True:
            time.sleep(10)
            r = c.get(f"{BASE}/batches/{bid}", headers=H, timeout=60)
            d = r.json()
            status = d.get("status")
            el = time.time() - t0
            print(f"  [{el:.0f}s] status={status} 请求数={d.get('request_counts')}")
            if status in ("completed", "failed", "cancelled", "expired"):
                break
            if el > 600:
                print("冒烟超时 10 分钟，放弃")
                break
        # 下载结果
        if status == "completed" and d.get("output_file_id"):
            r2 = c.get(f"{BASE}/files/{d['output_file_id']}/content", headers=H, timeout=120)
            print("output content len:", len(r2.content), "bytes")
            out = Path(r"E:\ai_test\PaiSmart-main\scripts\batch_smoke_out.jsonl")
            out.write_bytes(r2.content)
            # 统计
            vec_len = None
            ok = 0
            for line in out.read_text(encoding="utf-8").splitlines():
                item = json.loads(line)
                if item.get("response", {}).get("status_code") == 200:
                    ok += 1
                    if vec_len is None:
                        vec_len = len(item["response"]["body"]["data"][0]["embedding"])
            print(f"结果: 成功 {ok}/{n}, 向量维度 {vec_len}")
            print(f"总耗时 {time.time()-t0:.0f}s → 吞吐 {n/(time.time()-t0):.1f} 条/秒 ({n*60/(time.time()-t0):.0f} 条/分钟)")
            print(f"全量 28.3 万预测: {282894/(n/(time.time()-t0))/60:.0f} 分钟")
        else:
            print("batch 未完成:", status, r.text[:300])


if __name__ == "__main__":
    main()
