"""核心配置模块：pydantic-settings 加载环境变量，集中管理解析服务全部可调参数。

配置来源优先级：环境变量 > .env 文件 > 代码默认值。
所有环境变量前缀为 FINSIGHT_（如 FINSIGHT_ALLOWED_BASE_DIRS、FINSIGHT_OCR_ENABLED、
FINSIGHT_RERANK_API_KEY），与 Java 侧 application.yml 的 finsight.python-parse.* 命名风格对应。
"""
from __future__ import annotations

from functools import lru_cache
from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """解析微服务全局配置。

    属性:
        app_name: 服务名
        parse_workers: ProcessPoolExecutor 并发数（绕 GIL，默认 2，与 Java max-concurrency 对齐）
        allowed_base_dirs: filePath 白名单目录列表（realpath+前缀校验，防路径穿越）
        max_file_size_mb: 预检告警阈值（MB），超过仅告警不拒绝
        language: 默认识别语言 auto|zh|en
        ocr_enabled: 是否启用 PaddleOCR 兜底
        ocr_confidence_threshold: OCR 行置信度阈值，低于则丢弃
        ocr_scanned_char_threshold: 每页字符数低于该值且含图片时判为扫描页
        ocr_use_gpu: PaddleOCR 是否使用 GPU
        calc_max_steps: /calc 程序步数上限（防恶意超长程序）
        rerank_api_key: DashScope API key（环境变量 FINSIGHT_RERANK_API_KEY 注入，不硬编码；
            未配置时 /rerank 直接走规则分兜底）
        rerank_model / rerank_dashscope_url / rerank_timeout: 主方案 qwen3-reranker
        rerank_gte_model / rerank_gte_url / rerank_gte_timeout: 降级方案 gte-rerank
    """

    model_config = SettingsConfigDict(
        env_prefix="FINSIGHT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 服务与并发 ----
    app_name: str = "finsight-parse-service"
    parse_workers: int = Field(default=2, ge=1, le=8, description="解析并发数（默认 ProcessPool 绕 GIL）")
    # 执行后端：process（默认，ProcessPoolExecutor 绕 GIL）| thread（受限环境/超预算降级串行化兜底，
    # 对应设计稿风险#⑤"ProcessPoolExecutor 内存随并发增长，超预算降 Semaphore(1) 串行并提示"）
    executor_backend: str = Field(default="process", description="process|thread")
    # filePath 白名单：realpath 前缀校验防路径穿越；生产默认 /data/finsight/tmp
    allowed_base_dirs: List[str] = Field(
        default_factory=lambda: ["/data/finsight/tmp"],
        description="filePath 白名单目录列表",
    )
    # >28MB 预检告警阈值（设计稿：预估体积>28MB 告警，避免 Java 侧>32MB 整包缓冲）
    max_file_size_mb: float = Field(default=28.0, description="预检告警阈值（MB）")

    # ---- 语言与 OCR ----
    language: str = Field(default="auto", description="默认识别语言 auto|zh|en")
    ocr_enabled: bool = Field(default=True, description="是否启用 PaddleOCR 兜底")
    ocr_confidence_threshold: float = Field(default=0.6, ge=0.0, le=1.0, description="OCR 置信度阈值")
    ocr_scanned_char_threshold: int = Field(default=20, ge=0, description="扫描页字符数阈值")
    ocr_use_gpu: bool = Field(default=False, description="PaddleOCR 是否使用 GPU")
    ocr_render_resolution: int = Field(default=200, ge=72, le=400, description="PDF 页渲染 OCR 的分辨率 dpi")

    # ---- 版面 ----
    # 页眉页脚剔除：y<50 或 y>页高-50 的短文本（设计稿阈值）
    header_footer_margin_pt: float = Field(default=50.0, description="页眉页脚判定边距（pt）")
    short_text_max_len: int = Field(default=50, description="页眉页脚判定的文本长度上限")
    title_font_ratio: float = Field(default=1.3, description="标题字号判定：>正文基准*该值")
    column_gap_pt: float = Field(default=50.0, description="双栏判定的列距阈值（pt）")

    # ---- /calc 财务计算（本地实现，无外部调用）----
    calc_max_steps: int = Field(default=50, ge=1, le=500, description="/calc 程序步数上限（防恶意超长程序）")

    # ---- /rerank 重排（DashScope；key 必须经环境变量注入，禁止硬编码）----
    # 主方案：DashScope compatible-mode（OpenAI 兼容）qwen3-rerank
    rerank_api_key: Optional[str] = Field(
        default=None,
        description="DashScope API key（环境变量 FINSIGHT_RERANK_API_KEY 注入；未配置走规则分兜底）")
    rerank_model: str = Field(default="qwen3-rerank", description="主方案重排模型（百炼实际模型名，native API）")
    rerank_dashscope_url: str = Field(
        default="https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
        description="主方案 URL（DashScope native 端点，实测 qwen3-rerank 走 text-rerank/text-rerank）")
    rerank_timeout: float = Field(default=30.0, description="主方案重排 HTTP 超时（秒）")
    # 降级①：DashScope native gte-rerank（主方案 400/模型不存在或调用失败时）
    rerank_gte_model: str = Field(default="gte-rerank", description="降级方案模型（DashScope native）")
    rerank_gte_url: str = Field(
        default="https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/gte-rerank",
        description="降级方案 URL（native gte-rerank）")
    rerank_gte_timeout: float = Field(
        default=15.0, description="降级方案 HTTP 超时（秒，缩短以控制整体延迟）")

    def add_allowed_base_dir(self, directory: str) -> None:
        """追加白名单目录（测试/部署时按需调用）。"""
        if directory not in self.allowed_base_dirs:
            self.allowed_base_dirs.append(directory)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局 Settings 单例（lru_cache 保证进程内只加载一次）。"""
    return Settings()
