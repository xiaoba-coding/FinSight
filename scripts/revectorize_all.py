"""FinSight 重向量化脚本：对已解析入库的文件重新 embedding + ES 写入（不重新解析）。

用于批量入库时向量化失败后的补偿（如 DNS/API 限流）或 embedding 参数调整后重跑。
用法：
    python scripts/revectorize_all.py [--concurrency 2] [--limit N]
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

USERNAME = "finsight_test"
PASSWORD = "Test123456"


def login(base_url: str) -> str:
    """登录返回 Bearer token。"""
    r = httpx.post(f"{base_url}/api/v1/users/login",
                   json={"username": USERNAME, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    return r.json()["data"]["token"]


def revectorize_one(base_url: str, token: str, file_md5: str, index_name: str = "") -> dict:
    """对单个 fileMd5 执行仅向量化。"""
    headers = {"Authorization": f"Bearer {token}"}
    body = {"fileMd5": file_md5}
    if index_name:
        body["indexName"] = index_name
    try:
        r = httpx.post(f"{base_url}/api/v1/eval/revectorize", headers=headers,
                       json=body, timeout=1800)
        resp = r.json() if r.status_code == 200 else {"message": r.text[:200]}
        return {"fileMd5": file_md5, "status_code": r.status_code, **resp}
    except Exception as exc:  # noqa: BLE001
        return {"fileMd5": file_md5, "status_code": "ERR", "message": str(exc)[:150]}


def main() -> None:
    """读取 MySQL 中已入库的 fileMd5 列表并逐个重向量化。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8081")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--limit", type=int, default=0, help="仅处理前 N 个（调试用）")
    parser.add_argument("--index", default="", help="目标索引名（如 knowledge_base_v2 蓝绿重建用）")
    args = parser.parse_args()

    # 从 MySQL 读取已入库 fileMd5（通过 mysql 客户端命令行）
    import subprocess
    out = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--host=127.0.0.1", "--default-character-set=utf8mb4",
         "-N", "-e", "SELECT DISTINCT file_md5 FROM PaiSmart.document_vectors;"],
        capture_output=True, text=True, timeout=60)
    md5s = [line.strip() for line in out.stdout.splitlines() if line.strip()]
    if args.limit:
        md5s = md5s[:args.limit]
    print(f"待重向量化 {len(md5s)} 个文件, index={args.index or '(默认路由)'}")

    token = login(args.base_url)
    results = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = {pool.submit(revectorize_one, args.base_url, token, m, args.index): m for m in md5s}
        for i, fut in enumerate(as_completed(futures), 1):
            res = fut.result()
            results.append(res)
            print(f"[{i}/{len(md5s)}] {res['fileMd5'][:16]} -> {res.get('status_code')} {str(res.get('message'))[:60]}")

    ok = sum(1 for r in results if r.get("status_code") == 200)
    print(f"\n完成：成功 {ok}/{len(md5s)}")


if __name__ == "__main__":
    main()
