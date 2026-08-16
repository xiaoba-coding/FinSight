"""API 路由：POST /parse 本模块实现；POST /calc、POST /rerank 直接调用本地服务实现。

路由职责：
- /parse：白名单路径校验 → ProcessPoolExecutor(2) 提交解析（绕 GIL，并发真实生效）
  → 错误码映射（400 不可重试、5xx 可重试、OCR_MODEL_MISSING 200）；
- /calc：本地财务计算引擎（app.services.calc_service）——结构非法 400 INVALID_PROGRAM、
  语义失败 200 {result:null, unit:null, process_steps:[], message}；
- /rerank：本地重排服务（app.services.rerank_service）——DashScope 失败自动降级规则分，
  恒 200（结构非法 400 INVALID_REQUEST）。

同步服务经 run_in_executor(默认线程池) 执行，避免阻塞事件循环；/parse 进程池逻辑不变。
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.core.config import get_settings
from app.exceptions import ParseError, ParseUnsupportedError
from app.schemas.parse_request import ParseRequest
from app.service.parse_pipeline import run_parse_job
from app.services.calc_service import CalcProgramError, calculate as calc_calculate
from app.services.rerank_service import RerankRequestError, rerank as rerank_service

logger = logging.getLogger(__name__)

router = APIRouter()

# 契约错误体字段：error_code + message（docs/06-API设计.md §1.1）
_ERROR_BODY = {"error_code": "INTERNAL_ERROR", "message": "解析服务内部错误"}


# ----------------------------------------------------------------------
# POST /parse —— 本模块实现
# ----------------------------------------------------------------------
@router.post("/parse")
async def parse(req: ParseRequest, request: Request) -> Response:
    """解析 PDF：白名单校验后提交进程池执行。

    参数:
        req: ParseRequest（filePath/sourceFile/language）
        request: FastAPI Request（取 app.state.executor）
    返回:
        200 契约 JSON；400 错误体 {error_code, message}；500 内部错误
    """
    settings = get_settings()
    # 1. realpath + 白名单前缀校验，防路径穿越
    try:
        resolved = _check_allowed_path(req.filePath, settings.allowed_base_dirs)
    except ParseError as exc:
        return _error_response(400, exc.error_code, exc.message)

    executor = request.app.state.executor
    loop = asyncio.get_running_loop()
    # 2. ProcessPoolExecutor 提交，绕 GIL 让并发 2 真实生效
    try:
        result = await loop.run_in_executor(
            executor, run_parse_job, resolved, req.sourceFile, req.language)
    except ParseError as exc:
        # 3. 错误码映射：400 不可重试（Java 直达死信，不降级 Tika）
        return _error_response(400, exc.error_code, exc.message)
    except Exception as exc:  # noqa: BLE001
        # 未捕获异常 → 5xx 可重试 1 次后降级 Tika
        logger.exception("解析失败: %s", resolved)
        return _error_response(500, "INTERNAL_ERROR", f"解析内部错误: {exc}")
    return JSONResponse(content=result)


# ----------------------------------------------------------------------
# POST /calc —— 本地财务计算引擎（模块05）
# ----------------------------------------------------------------------
@router.post("/calc")
async def calc_endpoint(request: Request) -> Response:
    """财务计算：本地白名单解释器执行，无外部调用。

    参数:
        request: 原始请求（body: {"program": [...], "tables": {表名: Markdown}}）
    返回:
        200 契约结果：成功含 result/unit/process_steps（每步含 unit，主控裁决 #2）；
        200 语义失败：result=null + message（除零/表不存在/行不存在/单位不一致）；
        400 INVALID_PROGRAM：program 结构非法/op 不在白名单
    """
    body = await _read_json_body(request)
    if not isinstance(body, dict):
        return _error_response(400, "INVALID_PROGRAM", "请求体必须是 JSON 对象（{program, tables}）")
    loop = asyncio.get_running_loop()
    try:
        # 同步引擎放入默认线程池执行，避免阻塞事件循环
        result = await loop.run_in_executor(
            None, calc_calculate, body.get("program"), body.get("tables"))
    except CalcProgramError as exc:
        return _error_response(400, "INVALID_PROGRAM", exc.message)
    return JSONResponse(content=result)


# ----------------------------------------------------------------------
# POST /rerank —— 本地重排服务（模块04）
# ----------------------------------------------------------------------
@router.post("/rerank")
async def rerank_endpoint(request: Request) -> Response:
    """检索重排：DashScope 精排，失败自动降级规则分（接口恒可用）。

    参数:
        request: 原始请求（body: {"query": str, "docs": [{"index": int, "text": str}]})
    返回:
        200 [{index, score}]（0-1，按 score 降序）；400 INVALID_REQUEST（结构非法）
    """
    body = await _read_json_body(request)
    if not isinstance(body, dict):
        return _error_response(400, "INVALID_REQUEST", "请求体必须是 JSON 对象（{query, docs}）")
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None, rerank_service, body.get("query", ""), body.get("docs"))
    except RerankRequestError as exc:
        return _error_response(400, "INVALID_REQUEST", exc.message)
    return JSONResponse(content=result)


async def _read_json_body(request: Request) -> Optional[Any]:
    """读取请求 JSON 体；非法 JSON/空体返回 None（由调用方映射 400）。"""
    try:
        return await request.json()
    except Exception:  # noqa: BLE001  （json.JSONDecodeError / 空 body 等）
        return None


# ----------------------------------------------------------------------
# 路径白名单校验
# ----------------------------------------------------------------------
def _check_allowed_path(file_path: str, allowed_base_dirs: list) -> str:
    """realpath + 白名单前缀校验，防路径穿越。

    参数:
        file_path: 请求中的文件路径（可能含 ../ 等穿越片段）
        allowed_base_dirs: 白名单目录列表
    返回:
        realpath 规范化后的绝对路径
    异常:
        ParseError(PARSE_UNSUPPORTED): 路径不在白名单内
    """
    resolved = Path(file_path).expanduser().resolve(strict=False)
    for base in allowed_base_dirs:
        if _is_within(resolved, Path(base).expanduser().resolve()):
            return str(resolved)
    raise ParseUnsupportedError(f"filePath 不在 allowed-base-dir 白名单内: {file_path}")


def _is_within(path: Path, base: Path) -> bool:
    """判断 path 是否位于 base 之下（Windows 大小写不敏感）。"""
    p = str(path).lower()
    b = str(base).lower()
    sep = os.sep
    return p == b or p.startswith(b.rstrip("\\/") + sep)


def _error_response(status: int, error_code: str, message: str) -> JSONResponse:
    """构造契约错误体 {error_code, message}。"""
    return JSONResponse(status_code=status,
                        content={"error_code": error_code, "message": message})
