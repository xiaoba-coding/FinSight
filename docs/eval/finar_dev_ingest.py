# -*- coding: utf-8 -*-
"""FinAR-Bench dev 10 家 PDF 入库 knowledge_base_qwen3 + 归属迁移（finar_dev_ingest.py）

流程（每份）：MD5 → 查 ES qwen3 是否已有（userId=18）→ 无则 POST /api/v1/eval/ingest（同步向量化）
全部完成后：POST /api/v1/eval/ownership?toUserId=18（test-eval → 18，权限可见）。

规范：进度条（完成数/总数/百分比/ETA，flush=True）+ 并发（--concurrency 2 防压垮 TEI）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://localhost:8081"
USERNAME = "finsight_test"
PASSWORD = "Test123456"

DEV_CODES = ["603421", "603707", "600569", "600933", "603228",
             "600225", "603316", "600626", "603313", "603201"]
PDF_DIR = Path(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data")


def md5_of(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def es_has(token: str, file_md5: str) -> bool:
    """查 ES knowledge_base_qwen3 中该 fileMd5 是否已有 userId=18 的文档。"""
    r = httpx.post("https://127.0.0.1:9200/knowledge_base_qwen3/_search", verify=False, timeout=30,
                   auth=("elastic", "123456"),
                   json={"query": {"bool": {"must": [{"term": {"fileMd5": file_md5}},
                                                     {"term": {"userId.keyword": "18"}}]}}, "size": 0})
    return r.json()["hits"]["total"]["value"] > 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--skip-exists", action="store_true", help="跳过 ES 已存在(userId=18)的文件")
    args = ap.parse_args()

    login = httpx.post(f"{BASE}/api/v1/users/login",
                       json={"username": USERNAME, "password": PASSWORD}, timeout=30).json()
    token = login["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}

    files = []
    for code in DEV_CODES:
        pdf = PDF_DIR / f"{code}.pdf"
        if pdf.exists():
            files.append(pdf)
        else:
            print(f"⚠️ 缺少 PDF: {code}.pdf")
    print(f"待处理 {len(files)} 份 dev PDF（并发 {args.concurrency}）", flush=True)

    # 1. 存在性检查
    todo = []
    for f in files:
        md5 = md5_of(f)
        if args.skip_exists and es_has(token, md5):
            print(f"  [跳过] {f.name} 已在 qwen3 (userId=18)", flush=True)
            continue
        todo.append((f, md5))
    print(f"需 ingest: {len(todo)} 份", flush=True)

    # 2. 并发 ingest（同步向量化）
    results = []
    done = 0
    t0 = time.time()

    def ingest_one(item):
        f, md5 = item
        try:
            r = httpx.post(f"{BASE}/api/v1/eval/ingest", headers=headers, timeout=3600,
                           json={"fileMd5": md5, "filePath": str(f)})
            return {"name": f.name, "md5": md5, "status": r.status_code, "body": r.text[:100]}
        except Exception as e:
            return {"name": f.name, "md5": md5, "status": "ERR", "body": str(e)[:100]}

    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(ingest_one, it): it for it in todo}
        for fut in as_completed(futs):
            res = fut.result()
            results.append(res)
            done += 1
            el = time.time() - t0
            eta = (len(todo) - done) / (done / el) if el > 0 else 0
            print(f"[进度 {done}/{len(todo)} ({done / len(todo) * 100:.0f}%) 用时 {el / 60:.1f}min "
                  f"预计剩余 {eta / 60:.1f}min] {res['name']} -> {res['status']}", flush=True)

    ok = sum(1 for r in results if r["status"] == 200)
    print(f"\ningest 完成：成功 {ok}/{len(todo)}", flush=True)

    # 3. 归属迁移 test-eval → 18
    print("=== 归属迁移（test-eval → 18）===", flush=True)
    try:
        r = httpx.post(f"{BASE}/api/v1/eval/ownership", headers=headers,
                       params={"toUserId": "18"}, timeout=600)
        print(f"ownership: {r.status_code} {r.text[:120]}", flush=True)
    except Exception as e:
        print(f"ownership ERR: {str(e)[:120]}", flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
