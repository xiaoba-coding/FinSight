"""FinSight 解析微服务入口：/parse 解析、/calc 财务计算、/rerank 重排（均本地实现）。

启动方式（设计稿步骤1）:
    uvicorn app.main:app --port 8801 --workers 1

并发模型：ProcessPoolExecutor(max_workers=2) 提交解析任务绕 GIL，并发 2 真实生效；
内存超预算时可在 config 中调低 parse_workers（风险#⑤）。
/calc、/rerank 为轻量同步服务，路由层经 run_in_executor(默认线程池) 执行。
"""
from __future__ import annotations

import logging
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.core.config import get_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时创建执行池，关闭时回收。

    默认 ProcessPoolExecutor(max_workers=2) 绕 GIL（设计稿步骤1）；
    受限环境（如沙箱禁止命名管道）或内存超预算时可配置 FINSIGHT_EXECUTOR_BACKEND=thread
    降级为线程池（设计稿风险#⑤：超预算降级并提示）。
    """
    settings = get_settings()
    if settings.executor_backend == "thread":
        from concurrent.futures import ThreadPoolExecutor

        app.state.executor = ThreadPoolExecutor(max_workers=settings.parse_workers)
        logger.warning("executor_backend=thread：线程池兜底（仅受限环境/降级用，生产请用 process）")
    else:
        # Windows spawn 模式下子进程会重新 import 本模块，__main__ 保护避免递归启动
        app.state.executor = ProcessPoolExecutor(max_workers=settings.parse_workers)
    logger.info("%s 启动：端口 8801，解析并发 %d（backend=%s）",
                settings.app_name, settings.parse_workers, settings.executor_backend)
    yield
    app.state.executor.shutdown(wait=False, cancel_futures=True)
    logger.info("%s 关闭", settings.app_name)


app = FastAPI(
    title="finsight-parse-service",
    description="FinSight RAG PDF 解析微服务（模块01）：/parse 解析、/calc 财务计算、/rerank 重排",
    version="1.0",
    lifespan=lifespan,
)
app.include_router(router)


if __name__ == "__main__":
    import uvicorn

    # 设计稿：uvicorn --port 8801 --workers 1
    uvicorn.run("app.main:app", host="127.0.0.1", port=8801, workers=1)
