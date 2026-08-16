"""Rerank 重排服务（/rerank）：DashScope 精排 → 规则分兜底，接口恒可用。

模块职责
--------
- 输入 {"query": str, "docs": [{"index": int, "text": str}, …]}，
  输出 [{"index": int, "score": 0-1}, …]（按 score 降序，index 升序破平）；
- 主方案：DashScope compatible-mode POST /rerank（model=qwen3-reranker）；
- 降级①：主方案 400/模型不存在或调用失败 → DashScope native gte-rerank；
- 降级②：两者均失败（或未配置 API key）→ BM25 风格词频规则分（纯 Python，无外部依赖）
  —— 保证接口永远可用（docs/design/04-search-rerank.md §步骤4 降级链）；
- API key 从环境变量 FINSIGHT_RERANK_API_KEY 读取（不硬编码），未配置直接走规则分并记录告警。

调用方：app/api/routes.py 的 POST /rerank（经 run_in_executor 同步执行）。
"""
from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class RerankRequestError(Exception):
    """重排请求结构非法（路由层映射 HTTP 400 INVALID_REQUEST）。"""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class RerankUpstreamError(Exception):
    """DashScope 上游响应异常（内部信号，仅用于触发降级链，不对外暴露）。"""


# 规则分分词：CJK 逐字 + 英文/数字整词（纯 Python，供 BM25 兜底使用）
_CJK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-z0-9]+")
# 常见停用词（中英各一小组，仅用于规则分，避免噪声词主导分数）
_STOPWORDS = frozenset({
    "的", "了", "是", "在", "和", "与", "有", "为", "及", "或", "之", "其", "于", "等", "年", "月", "日",
    "a", "an", "the", "of", "and", "or", "to", "in", "for", "on", "with", "at", "by",
    "is", "are", "was", "were", "be", "it", "this", "that",
})


def _tokenize(text: str) -> List[str]:
    """分词：CJK 逐字 + 英文/数字整词，剔除停用词（供规则分使用）。"""
    return [t for t in _CJK_TOKEN_RE.findall(str(text).lower()) if t not in _STOPWORDS]


def _post_json(url: str, payload: dict, headers: Dict[str, str], timeout: float) -> dict:
    """httpx 同步 POST 并解析 JSON。

    参数:
        url: 目标 URL
        payload: JSON 请求体
        headers: 请求头（Authorization 等）
        timeout: HTTP 超时（秒）
    返回:
        响应 JSON
    异常:
        RerankUpstreamError: HTTP >= 400 或响应非 JSON
        httpx.HTTPError: 网络层失败（连接/超时），由调用方捕获触发降级
    """
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, json=payload, headers=headers)
    if resp.status_code >= 400:
        raise RerankUpstreamError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    return resp.json()


def _parse_dashscope_results(data: Any, items: List[dict]) -> List[dict]:
    """解析 DashScope 重排响应 → [{"index", "score"}]（兼容 compatible-mode 与 native 两种格式）。

    compatible-mode: {"results": [{"index": 0, "relevance_score": 0.87}, …]}
    native gte:      {"output": {"results": [{"index": 0, "relevance_score": 0.87}, …]}}

    参数:
        data: 上游响应 JSON
        items: 请求的 docs（保证输出覆盖全部 index）
    返回:
        按请求 docs 顺序的 [{"index", "score"}]（score 已夹取 0-1 并保留 4 位小数）
    异常:
        RerankUpstreamError: 缺少 results / 缺失某 index 分数（触发降级，避免丢文档）
    """
    raw: Any = None
    if isinstance(data, dict):
        raw = data.get("results")
        if raw is None:
            out = data.get("output")
            if isinstance(out, dict):
                raw = out.get("results")
    if not isinstance(raw, list):
        raise RerankUpstreamError("rerank 响应缺少 results")
    by_index: Dict[int, float] = {}
    for r in raw:
        if isinstance(r, dict) and "index" in r and "relevance_score" in r:
            by_index[int(r["index"])] = float(r["relevance_score"])
    result: List[dict] = []
    for d in items:
        score = by_index.get(d["index"])
        if score is None:
            raise RerankUpstreamError(f"rerank 响应缺失 index={d['index']} 的分数")
        result.append({"index": d["index"], "score": round(max(0.0, min(1.0, score)), 4)})
    return result


def _try_qwen3(settings: Any, query: str, items: List[dict]) -> Optional[List[dict]]:
    """主方案：DashScope native rerank API（qwen3-rerank）。

    实测端点（用户验证成功）：POST /api/v1/services/rerank/text-rerank/text-rerank
    请求体（native 格式）：{"model","input":{"query","documents"},"parameters":{"top_n"}}

    参数:
        settings: 全局配置（URL/模型/key/超时）
        query: 查询文本
        items: [{"index", "text"}]
    返回:
        分数列表；调用失败返回 None（触发降级① gte-rerank）
    """
    payload = {
        "model": settings.rerank_model,
        "input": {"query": query, "documents": [d["text"] for d in items]},
        "parameters": {"top_n": len(items)},
    }
    headers = {
        "Authorization": f"Bearer {settings.rerank_api_key}",
        "Content-Type": "application/json",
    }
    try:
        data = _post_json(settings.rerank_dashscope_url, payload, headers, settings.rerank_timeout)
    except Exception as exc:  # noqa: BLE001  —— 任何失败均进入降级链
        logger.warning("主方案重排模型[%s]调用失败（降级 gte-rerank）: %s", settings.rerank_model, exc)
        return None
    return _parse_dashscope_results(data, items)


def _try_gte(settings: Any, query: str, items: List[dict]) -> Optional[List[dict]]:
    """降级①：DashScope native gte-rerank（400/模型不存在或主方案失败时）。

    参数:
        settings: 全局配置（URL/模型/key/超时）
        query: 查询文本
        items: [{"index", "text"}]
    返回:
        分数列表；调用失败返回 None（触发降级② 规则分）
    """
    payload = {
        "model": settings.rerank_gte_model,
        "input": {"query": query, "documents": [d["text"] for d in items]},
        "parameters": {"top_n": len(items)},
    }
    headers = {
        "Authorization": f"Bearer {settings.rerank_api_key}",
        "X-DashScope-SDK": "python",
        "Content-Type": "application/json",
    }
    try:
        data = _post_json(settings.rerank_gte_url, payload, headers, settings.rerank_gte_timeout)
    except Exception as exc:  # noqa: BLE001
        logger.warning("gte-rerank 调用失败（降级规则分）: %s", exc)
        return None
    return _parse_dashscope_results(data, items)


def _rule_score(query: str, items: List[dict]) -> List[dict]:
    """降级②：BM25 风格词频相似度（纯 Python，无外部依赖，确定性可复现）。

    对每个查询词按 BM25 公式（k1=1.5, b=0.75）计算文档得分，再对全量文档
    min-max 归一化到 0-1；max==min 时全部取 0.5（对应设计稿缺失分补 0.5 约定）。

    参数:
        query: 查询文本
        items: [{"index", "text"}]
    返回:
        [{"index", "score"}]（未排序，调用方统一排序）
    """
    n = len(items)
    texts = [d["text"] for d in items]
    toks = [_tokenize(t) for t in texts]
    q_tokens = _tokenize(query)
    avgdl = sum(len(t) for t in toks) / n if n else 0.0
    k1, b = 1.5, 0.75
    raw: List[float] = []
    for toks_doc in toks:
        dl = len(toks_doc)
        tf: Dict[str, int] = {}
        for t in toks_doc:
            tf[t] = tf.get(t, 0) + 1
        score = 0.0
        for t in q_tokens:
            df = sum(1 for td in toks if t in td)  # 文档频率（含中文逐字，代价可控）
            if df == 0:
                continue
            idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            f = tf.get(t, 0)
            if f == 0:
                continue
            denom = f + k1 * (1 - b + b * (dl / avgdl if avgdl else 1.0))
            score += idf * (f * (k1 + 1)) / denom
        raw.append(score)
    lo, hi = min(raw), max(raw)
    if hi <= lo:
        normalized = [0.5] * n
    else:
        normalized = [(s - lo) / (hi - lo) for s in raw]
    return [{"index": items[i]["index"], "score": round(normalized[i], 4)} for i in range(n)]


def rerank(query: str, docs: Any, *, force_rule: bool = False) -> List[dict]:
    """执行重排：DashScope 精排 → 规则分兜底（接口恒可用，不抛上游异常）。

    参数:
        query: 查询文本
        docs: 候选文档列表 [{"index": int, "text": str}, …]（index 可省略，按序补）
        force_rule: 调试用，强制走规则分（跳过 DashScope）
    返回:
        [{"index": int, "score": float}]，score ∈ [0,1]，按 score 降序（index 升序破平）
    异常:
        RerankRequestError: docs 结构非法（路由层映射 400 INVALID_REQUEST）
    """
    # 1. 输入结构校验（/rerank 恒 200 指降级链；结构非法仍 400）
    if not isinstance(docs, list):
        raise RerankRequestError("docs 必须是数组")
    items: List[dict] = []
    for d in docs:
        if not isinstance(d, dict) or "text" not in d:
            raise RerankRequestError("docs 每项必须是 {index, text} 对象")
        idx = d.get("index")
        if idx is None:
            idx = len(items)  # index 缺省按出现顺序补
        if isinstance(idx, bool) or not isinstance(idx, int):
            raise RerankRequestError("docs 每项 index 必须是整数")
        items.append({"index": idx, "text": str(d.get("text", ""))})
    if not items:
        return []

    settings = get_settings()
    scored: Optional[List[dict]] = None
    if not force_rule and settings.rerank_api_key:
        # 降级链：qwen3（主）→ gte-rerank（降级①）→ 规则分（降级②）
        scored = _try_qwen3(settings, str(query), items)
        if scored is None:
            scored = _try_gte(settings, str(query), items)
    if scored is None:
        if not settings.rerank_api_key:
            logger.warning("未配置 FINSIGHT_RERANK_API_KEY，/rerank 走规则分兜底")
        scored = _rule_score(str(query), items)
    # 按 score 降序、index 升序排序（契约示例为降序）
    scored.sort(key=lambda x: (-x["score"], x["index"]))
    return scored
