"""请求模型：POST /parse 的 JSON 体契约（统一 JSON 体，废弃 multipart 描述）。

请求示例:
    {"filePath": "/data/finsight/tmp/xxx.pdf", "sourceFile": "xxx.pdf", "language": "auto"}
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class ParseRequest(BaseModel):
    """/parse 请求体：filePath 必填，sourceFile/language 可选。"""

    model_config = ConfigDict(extra="forbid")

    filePath: str = Field(description="PDF 绝对路径（须位于 allowed-base-dir 白名单内）")
    sourceFile: Optional[str] = Field(default=None, description="原始文件名（可选）")
    language: str = Field(default="auto", description="识别语言 auto|zh|en")
