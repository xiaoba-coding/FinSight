"""解析结果契约模型：字段名与唯一契约源 schemas/parse_result.schema.json 严格一致。

模块职责：
- 定义 BBox / ParseBlock / ParseResult pydantic 模型（extra="forbid" 防漂移）；
- 提供 assert_models_match_schema() 契约断言：模型字段键集与 Schema 文件逐项比对，
  防止代码与契约（主控裁决 #1：字段名锁定 blockType）漂移。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

# 唯一契约源路径：python/parse-service/schemas/parse_result.schema.json
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "parse_result.schema.json"


class BBox(BaseModel):
    """块外接矩形，单位 pt、左上原点（x0,y0 左上角，x1,y1 右下角）。"""

    model_config = ConfigDict(extra="forbid")

    x0: float = Field(description="左边界（pt）")
    y0: float = Field(description="上边界（pt）")
    x1: float = Field(description="右边界（pt）")
    y1: float = Field(description="下边界（pt）")


class ParseBlock(BaseModel):
    """单个解析块：七字段，字段名与 Schema 严格一致（blockType 为锁定名）。

    所有字段必填（输出契约保证七字段恒存在），与 Schema required 严格对齐。
    """

    model_config = ConfigDict(extra="forbid")

    blockId: str = Field(description="连续编号 b-001, b-002, …")
    blockType: str = Field(description="paragraph|table|header|footer；OCR 块归 paragraph")
    pageNo: int = Field(description="1 基页码")
    text: str = Field(description="块文本；table 块 text 为空")
    tableMarkdown: str = Field(description="表格 Markdown，非表格块为空串")
    headingPath: str = Field(description="标题全路径（\"/\" 分隔），无标题为 \"\"")
    bbox: BBox = Field(description="外接矩形（pt）")


class ParseResult(BaseModel):
    """/parse 响应契约：顶层九字段 + blocks 列表（全字段必填，输出恒含九字段）。"""

    model_config = ConfigDict(extra="forbid")

    docId: str = Field(description="fileMd5（文件内容 MD5）")
    sourceFile: str = Field(description="原始文件名")
    totalPages: int = Field(description="总页数")
    version: str = Field(description="契约版本，固定 1.0")
    scanned: bool = Field(description="是否含扫描页")
    ocrConfidence: Optional[float] = Field(description="OCR 平均置信度")
    ocrError: Optional[str] = Field(description="OCR 错误信号，如 OCR_MODEL_MISSING")
    blocks: List[ParseBlock] = Field(description="解析块列表")


def assert_models_match_schema() -> None:
    """契约断言：pydantic 模型字段与唯一契约源 Schema 逐项一致，不一致即抛 AssertionError。

    参数:
        无
    返回:
        None；断言失败抛 AssertionError
    异常:
        FileNotFoundError: Schema 文件缺失
        AssertionError: 字段名/必填项与 Schema 不一致
    """
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        contract = json.load(f)

    # 顶层九字段 + blocks
    top_props = contract["properties"]
    model_top = ParseResult.model_json_schema()
    assert set(top_props.keys()) == set(model_top["properties"].keys()), (
        f"顶层字段漂移: schema={sorted(top_props)} model={sorted(model_top['properties'])}"
    )
    assert set(contract["required"]) == set(model_top["required"]), (
        f"顶层必填项漂移: schema={sorted(contract['required'])} model={sorted(model_top['required'])}"
    )

    # Block 七字段（blockType 锁定）
    contract_block = contract["definitions"]["Block"]
    model_block = ParseBlock.model_json_schema()
    assert set(contract_block["properties"].keys()) == set(model_block["properties"].keys()), (
        f"Block 字段漂移: schema={sorted(contract_block['properties'])} model={sorted(model_block['properties'])}"
    )
    assert set(contract_block["required"]) == set(model_block["required"]), (
        f"Block 必填项漂移: schema={sorted(contract_block['required'])} model={sorted(model_block['required'])}"
    )

    # BBox 四字段
    contract_bbox = contract["definitions"]["BBox"]
    model_bbox = BBox.model_json_schema()
    assert set(contract_bbox["properties"].keys()) == set(model_bbox["properties"].keys()), (
        f"BBox 字段漂移: schema={sorted(contract_bbox['properties'])} model={sorted(model_bbox['properties'])}"
    )
    assert set(contract_bbox["required"]) == set(model_bbox["required"]), "BBox 必填项漂移"
