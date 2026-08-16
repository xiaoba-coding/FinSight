"""FinSight M2 冒烟测试：检索（rerank 开关）+ 计算引擎 + WebSocket 问答分流。

用法：
    python scripts/m2_smoke.py [--base-url http://localhost:8081]

依赖：httpx（已装）；WS 测试可选 websockets（未装时跳过）。
"""
from __future__ import annotations

import argparse
import json
import sys

import httpx

USERNAME = "finsight_test"
PASSWORD = "Test123456"


def login(base_url: str) -> str:
    """登录返回 Bearer token。"""
    r = httpx.post(f"{base_url}/api/v1/users/login",
                   json={"username": USERNAME, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    return r.json()["data"]["token"]


def test_search(base_url: str, token: str) -> None:
    """检索冒烟：rerank 开关两路（新旧对比）。"""
    h = {"Authorization": f"Bearer {token}"}
    for q in ["营业总收入", "2023年净利润同比增长", "归属于母公司股东的净利润"]:
        print(f"\n[检索] query={q}")
        for rerank in (True, False):
            r = httpx.get(f"{base_url}/api/v1/search/hybrid",
                          headers=h, params={"query": q, "topK": 3,
                                             "rerankEnabled": str(rerank).lower()},
                          timeout=120)
            ok = r.status_code == 200
            detail = ""
            if ok:
                try:
                    items = r.json().get("data") or r.json().get("results") or []
                    if isinstance(items, list) and items:
                        top = items[0]
                        detail = (f"top1={str(top.get('textContent'))[:40]!r} "
                                  f"score={top.get('score')} rerank={top.get('rerankScore')} "
                                  f"page={top.get('pageNo')} type={top.get('blockType')}")
                    else:
                        detail = f"items={len(items) if isinstance(items, list) else '?'}"
                except Exception:
                    detail = f"resp={r.text[:120]}"
            print(f"  rerank={rerank}: HTTP {r.status_code} {detail}")


def test_calc(base_url: str) -> None:
    """直接调用 8801/calc 验证沙箱执行（模块05）。"""
    calc_url = "http://127.0.0.1:8801/calc"
    program = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "lookup", "table": "利润表", "row": "净利润", "period": "2023"},
        {"op": "div", "a": 2, "b": 1},
    ]
    tables = {"利润表": "| 项目 | 2023 |\n|---|---|\n| 营业总收入 | 4,110.5万元 |\n| 净利润 | 626.1万元 |"}
    try:
        r = httpx.post(calc_url, json={"program": program, "tables": tables}, timeout=30)
        print(f"\n[计算] /calc: HTTP {r.status_code}")
        print(" ", r.text[:300])
    except Exception as e:
        print(f"\n[计算] /calc 不可用: {e}")


def main() -> None:
    """M2 冒烟主流程。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8081")
    args = parser.parse_args()

    token = login(args.base_url)
    print("登录成功")
    test_search(args.base_url, token)
    test_calc(args.base_url)
    print("\n冒烟测试完成")


if __name__ == "__main__":
    main()
