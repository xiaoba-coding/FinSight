"""英文 10-K 入库脚本：将 data/pdf_en 下的 SEC 10-K HTML 入库（走 Python HTML 解析分支）。

流程（每份）：
1. 计算文件 MD5；
2. POST /api/v1/eval/ingest {fileMd5, filePath} → Java 主链路（Python HTML 解析 → 层级分块 → 向量化 → ES）。

用法：
    python scripts/ingest_10k.py [--dir data/pdf_en] [--concurrency 1]
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

USERNAME = "finsight_test"
PASSWORD = "Test123456"


def md5_of_file(path: Path) -> str:
    """计算文件 MD5（分块读取）。"""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ingest_one(base_url: str, token: str, path: Path) -> dict:
    """入库单个 HTML：MD5 → eval/ingest（直接使用原路径）。"""
    file_md5 = md5_of_file(path)
    headers = {"Authorization": f"Bearer {token}"}
    # HTML 解析快（~0.1s），但向量化 1000-2000 chunks 需几分钟
    r = httpx.post(f"{base_url}/api/v1/eval/ingest", headers=headers, timeout=3600,
                   json={"fileMd5": file_md5, "filePath": str(path)})
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {"message": r.text[:200]}
    return {"path": path.name, "fileMd5": file_md5, "status_code": r.status_code, **body}


def main() -> None:
    """英文 10-K 批量入库主流程。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=r"E:\ai_test\PaiSmart-main\data\pdf_en")
    parser.add_argument("--base-url", default="http://localhost:8081")
    parser.add_argument("--concurrency", type=int, default=1)
    args = parser.parse_args()

    files = sorted(Path(args.dir).glob("*.htm")) + sorted(Path(args.dir).glob("*.html"))
    if not files:
        print(f"目录 {args.dir} 下没有 HTML 文件")
        sys.exit(1)
    print(f"待入库 {len(files)} 份英文 10-K")

    login = httpx.post(f"{args.base_url}/api/v1/users/login",
                       json={"username": USERNAME, "password": PASSWORD}, timeout=30).json()
    token = login["data"]["token"]
    results = []

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = {pool.submit(ingest_one, args.base_url, token, f): f for f in files}
        for i, fut in enumerate(as_completed(futures), 1):
            f = futures[fut]
            try:
                res = fut.result()
                results.append(res)
                print(f"[{i}/{len(files)}] {f.name[:36]:38s} -> {res.get('status_code')} "
                      f"chunks={res.get('chunkCount', '?')} msg={str(res.get('message'))[:60]}")
            except Exception as exc:  # noqa: BLE001
                results.append({"path": f.name, "status_code": "ERR", "message": str(exc)[:120]})
                print(f"[{i}/{len(files)}] {f.name[:36]:38s} -> ERR {str(exc)[:120]}")
            time.sleep(2)

    ok = sum(1 for r in results if r.get("status_code") == 200)
    print(f"\n完成：成功 {ok}/{len(files)}")


if __name__ == "__main__":
    main()
