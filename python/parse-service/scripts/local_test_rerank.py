# -*- coding: utf-8 -*-
"""本地验证脚本：/rerank 重排服务（模块04）——主方案 / 降级链 / 规则分兜底。

运行：python scripts/local_test_rerank.py
（在 python/parse-service 目录下；直接调用 rerank_service，并叠加 FastAPI TestClient 路由级验证）

覆盖：
1. 规则分兜底（未配置 FINSIGHT_RERANK_API_KEY）：BM25 词频相似度，归一化 0-1，按 score 降序；
2. 主方案 mock：DashScope compatible-mode qwen3-reranker 响应解析（{"results":[{index,relevance_score}]}）；
3. 降级① mock：qwen3 400/模型不存在 → gte-rerank native 响应解析（{"output":{"results":[...]}}）；
4. 降级② mock：qwen3 与 gte 均失败（HTTP 500 + 网络异常）→ 规则分兜底（接口恒可用）；
5. 路由级（TestClient）：/rerank 恒 200，输出 [{"index","score"}]。

可选真实调用：设置环境变量 FINSIGHT_RERANK_API_KEY 且网络可达时加 --live 走一次真实 DashScope
（默认关闭；未配置 key 时 --live 自动退化为规则分，仅记录告警）。

结果追加写入 python/parse-service/TEST_M2_RESULT.md（rerank 部分）。
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from unittest.mock import patch

# 保证 app 包可导入（无论从何目录运行）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.rerank_service import rerank  # noqa: E402

OUT_MD = Path(__file__).resolve().parents[1] / "TEST_M2_RESULT.md"

# 将 rerank_service 的日志（降级告警）路由到 stdout，避免 stderr 噪声
_log_handler = logging.StreamHandler(sys.stdout)
_log_handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
logging.getLogger("app.services.rerank_service").addHandler(_log_handler)
logging.getLogger("app.services.rerank_service").setLevel(logging.INFO)

QUERY = "2023年营业总收入同比增长"
DOCS = [
    {"index": 0, "text": "公司2023年营业总收入为4,110.5万元，同比增长5.66%。"},
    {"index": 1, "text": "公司2023年净利润为626.1万元，毛利率为15.23%。"},
    {"index": 2, "text": "本公司主要产品为智能穿戴设备，销往东南亚市场。"},
]

checks: list = []  # (name, ok, detail)


def check(name: str, ok: bool, detail: str = "") -> None:
    """记录并打印单项校验结果。"""
    checks.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {detail}" if detail else ""))


class FakeSettings:
    """测试用配置（等价于 FINSIGHT_* 环境变量注入后的 Settings）。"""

    rerank_api_key = None
    rerank_model = "qwen3-reranker"
    rerank_dashscope_url = "https://dashscope.aliyuncs.com/compatible-mode/v1/rerank"
    rerank_gte_url = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/gte-rerank"
    rerank_gte_model = "gte-rerank"
    rerank_timeout = 30.0
    rerank_gte_timeout = 15.0


class FakeResp:
    """模拟 httpx 响应。"""

    def __init__(self, status: int, payload=None, text: str = ""):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


class FakeClient:
    """模拟 httpx.Client：共享响应队列（每次 post 消费一个，保证降级链按序触发）。"""

    def __init__(self, responses: list, **kwargs):
        self._responses = responses
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, **kwargs):
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def run_with_mock(responses: list, api_key: str = "sk-test", query=QUERY, docs=DOCS):
    """以 mock httpx 响应队列执行 rerank，返回 (输出, HTTP 尝试次数)。"""
    attempts: list = []

    class _FakeSettings(FakeSettings):
        rerank_api_key = api_key

    with patch("app.services.rerank_service.get_settings", return_value=_FakeSettings()):
        with patch("app.services.rerank_service.httpx.Client",
                   lambda *a, **k: attempts.append(1) or FakeClient(responses, **k)):
            out = rerank(query, docs)
    return out, len(attempts)


def main() -> int:
    print("=" * 60)
    print("/rerank 重排服务本地验证")
    print("=" * 60)

    # ---- 用例1：未配置 API key → 规则分兜底 ----
    with patch("app.services.rerank_service.get_settings", return_value=FakeSettings()):
        out1 = rerank(QUERY, DOCS)
    check("用例1 规则分 输出为数组且 3 项", isinstance(out1, list) and len(out1) == 3,
          json.dumps(out1, ensure_ascii=False))
    check("用例1 分数均在 [0,1] 且按 score 降序",
          all(0.0 <= s["score"] <= 1.0 for s in out1)
          and [s["score"] for s in out1] == sorted((s["score"] for s in out1), reverse=True))
    check("用例1 相关文档(收入增长)排第一", out1[0]["index"] == 0,
          f"首项 index={out1[0]['index']} score={out1[0]['score']}")
    check("用例1 index 覆盖完整", sorted(s["index"] for s in out1) == [0, 1, 2])

    # ---- 用例2：主方案 mock（qwen3-reranker 成功）----
    qwen3_payload = {"results": [
        {"index": 0, "relevance_score": 0.95},
        {"index": 1, "relevance_score": 0.12},
        {"index": 2, "relevance_score": 0.03},
    ]}
    out2, attempts2 = run_with_mock([FakeResp(200, qwen3_payload)])
    check("用例2 qwen3 主方案：分数透传 0.95/0.12/0.03 且降序",
          [s["score"] for s in out2] == [0.95, 0.12, 0.03],
          json.dumps(out2, ensure_ascii=False))
    check("用例2 HTTP 尝试次数 = 1（未触发降级）", attempts2 == 1, f"尝试 {attempts2} 次")

    # ---- 用例3：降级① mock（qwen3 400/模型不存在 → gte-rerank 成功）----
    out3, attempts3 = run_with_mock([
        FakeResp(400, {"error": {"code": "InvalidParameter", "message": "model not found"}}),
        FakeResp(200, {"output": {"results": [
            {"index": 0, "relevance_score": 0.88},
            {"index": 1, "relevance_score": 0.21},
            {"index": 2, "relevance_score": 0.05},
        ]}}),
    ])
    check("用例3 qwen3 400 → gte 成功：分数 0.88/0.21/0.05",
          [s["score"] for s in out3] == [0.88, 0.21, 0.05],
          json.dumps(out3, ensure_ascii=False))
    check("用例3 HTTP 尝试次数 = 2（降级链走了一步）", attempts3 == 2, f"尝试 {attempts3} 次")

    # ---- 用例4：降级② mock（qwen3 500 + gte 网络异常 → 规则分兜底）----
    import httpx as _httpx

    out4, attempts4 = run_with_mock([
        FakeResp(500, {}, "server error"),
        _httpx.ConnectError("connection refused"),
    ])
    check("用例4 双失败 → 规则分兜底（接口恒可用）", isinstance(out4, list) and len(out4) == 3,
          json.dumps(out4, ensure_ascii=False))
    check("用例4 规则分 0-1 降序", all(0.0 <= s["score"] <= 1.0 for s in out4)
          and [s["score"] for s in out4] == sorted((s["score"] for s in out4), reverse=True))
    check("用例4 HTTP 尝试次数 = 2（两次后兜底）", attempts4 == 2, f"尝试 {attempts4} 次")

    # ---- 用例5：同分文档 → 规则分归一化取 0.5（设计稿 max==min 约定）----
    with patch("app.services.rerank_service.get_settings", return_value=FakeSettings()):
        out5 = rerank("模糊查询词", [{"index": 7, "text": "aaaa"}, {"index": 8, "text": "bbbb"}])
    check("用例5 无重叠词 → 双 0.5", [s["score"] for s in out5] == [0.5, 0.5],
          json.dumps(out5, ensure_ascii=False))

    # ---- 用例6：路由级契约（TestClient；mock 无 key → 规则分恒 200）----
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        with patch("app.services.rerank_service.get_settings", return_value=FakeSettings()):
            resp = client.post("/rerank", json={"query": QUERY, "docs": DOCS})
        check("路由 /rerank → 200", resp.status_code == 200, str(resp.status_code))
        body = resp.json()
        check("路由 /rerank 输出 [{index,score}] 且降序",
              isinstance(body, list) and len(body) == 3 and "index" in body[0] and "score" in body[0]
              and [s["score"] for s in body] == sorted((s["score"] for s in body), reverse=True))
        bad = client.post("/rerank", json={"query": QUERY, "docs": "not-a-list"})
        check("路由 /rerank 结构非法 → 400 INVALID_REQUEST",
              bad.status_code == 400 and bad.json().get("error_code") == "INVALID_REQUEST",
              json.dumps(bad.json(), ensure_ascii=False))

    # ---- 可选真实调用（--live）----
    live_note = "未启用（默认 mock；如需真实 DashScope 调用请设 FINSIGHT_RERANK_API_KEY 并加 --live）"
    if "--live" in sys.argv:
        import os

        key = os.environ.get("FINSIGHT_RERANK_API_KEY")
        if key:
            out_live = rerank(QUERY, DOCS)
            live_note = ("真实调用输出（若分数全部相同说明 key 无效/网络失败走了规则分兜底）: "
                         + json.dumps(out_live, ensure_ascii=False))
            print("LIVE:", live_note)
        else:
            live_note = "--live 但未设置 FINSIGHT_RERANK_API_KEY，跳过真实调用（走规则分兜底逻辑已验证）"

    # ---- 追加写入 TEST_M2_RESULT.md ----
    lines = [
        "",
        "## 3. /rerank 重排服务",
        "",
        "### 3.1 校验汇总",
    ]
    for name, ok, detail in checks:
        lines.append(f"- [{'PASS' if ok else 'FAIL'}] {name}"
                     + (f"（{detail}）" if detail else ""))
    lines += [
        "",
        "### 3.2 实际输出样例",
        "",
        f"**查询**: `{QUERY}`",
        "",
        "**docs（index: text）**",
    ]
    for d in DOCS:
        lines.append(f"- `{d['index']}`: {d['text']}")
    lines += [
        "",
        "**① 规则分兜底（未配置 API key，BM25 词频相似度归一化）**",
        "```json",
        json.dumps(out1, ensure_ascii=False, indent=2),
        "```",
        "",
        "**② 主方案 mock（qwen3-reranker 成功）**",
        "```json",
        json.dumps(out2, ensure_ascii=False, indent=2),
        "```",
        "",
        "**③ 降级① mock（qwen3 400/模型不存在 → gte-rerank）**",
        "```json",
        json.dumps(out3, ensure_ascii=False, indent=2),
        "```",
        "",
        "**④ 降级② mock（qwen3 与 gte 均失败 → 规则分兜底）**",
        "```json",
        json.dumps(out4, ensure_ascii=False, indent=2),
        "```",
        "",
        "## 4. 结论与遗留问题",
        "- 结论：/calc 白名单引擎与 /rerank 降级链均按契约工作（详见上方 PASS 明细与输出样例）。",
        f"- /rerank 真实 DashScope 调用：{live_note}。",
        "- 遗留：",
        "  - 行名同义词表为保守初始集（营业总收入↔营业收入 等），冷门科目依赖包含匹配/精确匹配；",
        "  - unit_convert 目前限定金额族与百分比；复合单位（如 元/股）暂不支持，属后续扩展；",
        "  - 规则分兜底为词频级（非语义），真实环境应依赖 DashScope 精排，规则分仅保证接口可用；",
        "  - /calc 数值缺失（如单元格为 '—'）判定为语义失败（200 result=null），若上游期望跳过缺失需另行约定。",
    ]
    existing = OUT_MD.read_text(encoding="utf-8") if OUT_MD.exists() else ""
    OUT_MD.write_text(existing.rstrip() + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nTEST_M2_RESULT.md（rerank 部分）已追加: {OUT_MD}")

    failed = [c for c in checks if not c[1]]
    print("\n--- /rerank 校验汇总 ---")
    print(f"通过 {len(checks) - len(failed)}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
