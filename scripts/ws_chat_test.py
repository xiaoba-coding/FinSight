"""FinSight M2 WebSocket 联调测试：计算分流（calc 事件）与 QA 问答（citation 事件）。

用法：
    python scripts/ws_chat_test.py
"""
from __future__ import annotations

import asyncio
import json

import httpx
import websockets

BASE = "http://localhost:8081"
WS_BASE = "ws://localhost:8081"


async def recv_until_completion(ws, label: str, timeout: float = 120.0) -> list:
    """接收事件直到 completion/error，返回事件列表。"""
    events = []
    try:
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                ev = {"type": "raw", "content": raw[:100]}
            events.append(ev)
            etype = ev.get("type")
            if etype == "completion" or etype == "error":
                break
    except asyncio.TimeoutError:
        events.append({"type": "TIMEOUT"})
    print(f"\n=== {label} === 收到 {len(events)} 个事件")
    for ev in events:
        t = ev.get("type")
        if t == "calc":
            print(f"  [calc] calculable={ev.get('calculable')} result={ev.get('result')} "
                  f"unit={ev.get('unit')} steps={len(ev.get('steps') or [])}")
            for s in (ev.get("steps") or [])[:4]:
                print(f"         step: {s.get('step')} = {s.get('value')} {s.get('unit')}")
        elif t == "citation":
            cits = ev.get("citations") or []
            print(f"  [citation] {len(cits)} 条引用")
            for c in cits[:3]:
                print(f"         page={c.get('pageNo')} type={c.get('blockType')} "
                      f"snippet={str(c.get('snippet'))[:40]!r}")
        elif t == "chunk":
            pass  # 流式文本，略
        elif t == "status":
            print(f"  [status] {ev.get('message')}")
        elif t == "completion":
            print(f"  [completion] {ev.get('status')}")
        elif t == "error":
            print(f"  [error] {ev.get('message')}")
    return events


async def main() -> None:
    """WS 联调：计算问题 + QA 问题。"""
    # 1. 登录拿 JWT（用于 WS URL）
    login = httpx.post(f"{BASE}/api/v1/users/login",
                       json={"username": "finsight_test", "password": "Test123456"}).json()
    token = login["data"]["token"]
    print("登录成功，token:", token[:24], "...")

    uri = f"{WS_BASE}/chat/{token}"
    async with websockets.connect(uri, max_size=20 * 1024 * 1024) as ws:
        # 2. 计算问题（CALC 分流）
        q1 = "2023年营业总收入同比增长率是多少？"
        print(f"\n>>> 发送计算问题: {q1}")
        await ws.send(q1)
        await recv_until_completion(ws, "计算分流")

        # 3. QA 问题（检索+生成）
        q2 = "公司的主要业务是什么？"
        print(f"\n>>> 发送 QA 问题: {q2}")
        await ws.send(q2)
        evs = await recv_until_completion(ws, "QA 问答", timeout=180.0)
        # 打印部分流式文本
        chunks = [e.get("content", "") for e in evs if e.get("type") == "chunk"]
        if chunks:
            print(f"  流式回答摘要: {''.join(chunks)[:120]}...")


if __name__ == "__main__":
    asyncio.run(main())
