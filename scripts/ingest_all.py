"""FinSight RAG 批量入库脚本：将 data/pdf 下的年报 PDF 批量经 eval/ingest 走生产链路入库。

流程（每个文件）：
1. 复制到 allowed-base-dir（data/parse-tmp，Python 解析服务白名单）；
2. 计算 MD5；
3. POST /api/v1/eval/ingest {fileMd5, filePath} → Java 主链路（Python 结构化解析 → 层级分块 → 向量化 → ES）。

用法：
    python scripts/ingest_all.py [--dir data/pdf] [--base-url http://localhost:8081] [--concurrency 2]

注释规范：模块 docstring、函数 docstring、关键步骤中文注释。
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

# 测试账号（开发期；M4 前改用 ADMIN 或独立评测账号）
USERNAME = "finsight_test"
PASSWORD = "Test123456"


def md5_of_file(path: Path) -> str:
    """计算文件 MD5（分块读取，避免大文件占用内存）。"""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def login(base_url: str) -> str:
    """登录并返回 Bearer token。"""
    r = httpx.post(f"{base_url}/api/v1/users/login",
                   json={"username": USERNAME, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    return r.json()["data"]["token"]


def ingest_one(base_url: str, token: str, pdf_path: Path) -> dict:
    """入库单个 PDF：计算 MD5 → eval/ingest（直接使用原路径，无需复制）。

    返回:
        {path, fileMd5, status_code, chunkCount, message}
    """
    file_md5 = md5_of_file(pdf_path)

    headers = {"Authorization": f"Bearer {token}"}
    # 单份可能 10+ 分钟（解析 ~100s + 向量化数千 chunks），超时给足
    r = httpx.post(f"{base_url}/api/v1/eval/ingest", headers=headers, timeout=3600,
                   json={"fileMd5": file_md5, "filePath": str(pdf_path)})
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {"message": r.text[:200]}
    return {"path": pdf_path.name, "fileMd5": file_md5,
            "status_code": r.status_code, **body}


def main() -> None:
    """批量入库主流程：遍历 PDF → 并发提交 ingest。"""
    parser = argparse.ArgumentParser(description="FinSight 批量入库脚本")
    parser.add_argument("--dir", default=r"E:\ai_test\PaiSmart-main\data\pdf", help="PDF 目录")
    parser.add_argument("--base-url", default="http://localhost:8081", help="后端地址")
    parser.add_argument("--concurrency", type=int, default=2, help="并发数（Python 解析服务并发上限 2）")
    args = parser.parse_args()

    pdf_dir = Path(args.dir)
    files = sorted(pdf_dir.glob("*.pdf"))
    if not files:
        print(f"目录 {pdf_dir} 下没有 PDF")
        sys.exit(1)
    print(f"待入库 {len(files)} 份 PDF")

    token = login(args.base_url)
    results: list[dict] = []

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = {pool.submit(ingest_one, args.base_url, token, f): f for f in files}
        for i, fut in enumerate(as_completed(futures), 1):
            f = futures[fut]
            try:
                res = fut.result()
                results.append(res)
                print(f"[{i}/{len(files)}] {f.name[:40]:42s} -> {res.get('status_code')} "
                      f"chunks={res.get('chunkCount', '?')} msg={str(res.get('message'))[:60]}")
            except Exception as exc:  # noqa: BLE001
                results.append({"path": f.name, "status_code": "ERR", "message": str(exc)[:120]})
                print(f"[{i}/{len(files)}] {f.name[:40]:42s} -> ERR {str(exc)[:120]}")

    # 汇总
    ok = sum(1 for r in results if r.get("status_code") == 200)
    print(f"\n完成：成功 {ok}/{len(files)}")
    with open(Path(__file__).parent.parent / "docs" / "eval" / "ingest_result.md", "w", encoding="utf-8") as out:
        out.write("# 批量入库结果\n\n| 文件 | fileMd5 | status | chunks | message |\n|---|---|---|---|---|\n")
        for r in results:
            out.write(f"| {r.get('path','')} | {r.get('fileMd5','')} | {r.get('status_code')} "
                      f"| {r.get('chunkCount','?')} | {str(r.get('message',''))[:80]} |\n")


if __name__ == "__main__":
    main()
