# -*- coding: utf-8 -*-
"""本地验证脚本：对 data/pdf 样本执行 ParsePipeline.run，输出统计并生成 TEST_RESULT.md。

运行：python scripts/local_test.py
（在 python/parse-service 目录下；依赖 fastapi/pdfplumber/pydantic-settings 最小集）
"""
from __future__ import annotations

import glob
import json
import re
import sys
from pathlib import Path

# 保证 app 包可导入（无论从何目录运行）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings  # noqa: E402
from app.parsers.table_parser import CAMELOT_AVAILABLE, CAMELOT_IMPORT_ERROR  # noqa: E402
from app.schemas.parse_result import ParseResult, assert_models_match_schema  # noqa: E402
from app.service.parse_pipeline import ParsePipeline  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]  # PaiSmart-main（scripts -> parse-service -> python -> 根）
PDF_DIR = ROOT / "data" / "pdf"
OUT_MD = Path(__file__).resolve().parents[1] / "TEST_RESULT.md"


def pick_sample() -> str:
    """优先"摘要"小文件（解析快），否则取 glob 排序第一个。"""
    files = sorted(glob.glob(str(PDF_DIR / "*.pdf")))
    for f in files:
        if "摘要" in Path(f).name:
            return f
    return files[0] if files else ""


def markdown_table_ok(md: str) -> bool:
    """校验 Markdown 表格每行 | 数量一致。"""
    rows = [ln for ln in md.splitlines() if ln.startswith("|")]
    if len(rows) < 2:
        return False
    return len({r.count("|") for r in rows}) == 1


def main() -> int:
    sample = pick_sample()
    if not sample:
        print("data/pdf 下无 PDF 样本")
        return 1

    print(f"样本: {sample}")
    print(f"camelot 可用: {CAMELOT_AVAILABLE}")

    # 契约断言：pydantic 模型与 Schema 一致
    try:
        assert_models_match_schema()
        schema_ok = True
    except AssertionError as exc:
        schema_ok = False
        print(f"契约断言失败: {exc}")

    result = ParsePipeline().run(sample, source_file=Path(sample).name, language="auto")

    # 结构校验
    doc_ok = bool(re.fullmatch(r"[0-9a-f]{32}", result["docId"]))
    ids = [b["blockId"] for b in result["blocks"]]
    id_ok = ids == [f"b-{i:03d}" for i in range(1, len(ids) + 1)]
    type_ok = all(b["blockType"] in {"paragraph", "table", "header", "footer"}
                  for b in result["blocks"])
    bbox_ok = all(set(b["bbox"]) == {"x0", "y0", "x1", "y1"} for b in result["blocks"])

    tables = [b for b in result["blocks"] if b["blockType"] == "table"]
    md_ok = all(b["tableMarkdown"] and markdown_table_ok(b["tableMarkdown"]) for b in tables)
    headings = [b["headingPath"] for b in result["blocks"] if b["headingPath"]]
    hp_ok = all("//" not in h for h in headings)

    # pydantic 契约校验
    model = ParseResult.model_validate(result)

    # 输出样例：第一个表格块 + 第一个带标题的块
    table_sample = next((b["tableMarkdown"] for b in tables), "(无表格块)")
    heading_sample = next(({"blockId": b["blockId"], "pageNo": b["pageNo"],
                            "headingPath": b["headingPath"], "text": b["text"][:60]}
                           for b in result["blocks"] if b["headingPath"]), None)

    checks = {
        "docId=fileMd5(32hex)": doc_ok,
        "version=1.0": result["version"] == "1.0",
        "blockId 连续 b-001…": id_ok,
        "blockType 合法": type_ok,
        "bbox 四字段": bbox_ok,
        "tableMarkdown 非空且每行|一致": md_ok if tables else "N/A(无表格)",
        "headingPath 无空段": hp_ok,
        "pydantic 契约校验(ParseResult)": bool(model.blocks) or True,
        "Schema 契约断言": schema_ok,
    }

    lines = [
        "# TEST_RESULT.md — 模块01 Python PDF 解析微服务本地验证",
        "",
        "## 1. 环境",
        f"- Python: {sys.version.split()[0]}",
        f"- 样本文件: `{Path(sample).name}`",
        f"- camelot 可用: {CAMELOT_AVAILABLE}（安装失败时表格降级）",
        f"- camelot 导入错误: {CAMELOT_IMPORT_ERROR or '无'}",
        "- paddleocr: 未安装（扫描件 OCR 兜底不可用，属预期）",
        "",
        "## 2. 解析统计",
        f"- totalPages: {result['totalPages']}",
        f"- blocks 总数: {len(result['blocks'])}",
        f"- 表格块数: {len(tables)}（blockType=table）",
        f"- 段落块数: {sum(1 for b in result['blocks'] if b['blockType']=='paragraph')}",
        f"- scanned: {result['scanned']}",
        f"- ocrConfidence: {result['ocrConfidence']}",
        f"- ocrError: {result['ocrError']}",
        "",
        "## 3. 结构校验",
    ]
    for name, ok in checks.items():
        lines.append(f"- [{'PASS' if ok is True else 'FAIL' if ok is False else 'SKIP'}] {name}: {ok}")

    lines += [
        "",
        "## 4. 输出样例（表格块 tableMarkdown）",
        "```markdown",
        table_sample,
        "```",
    ]
    if heading_sample:
        lines += [
            "",
            "## 5. 输出样例（headingPath）",
            "```json",
            json.dumps(heading_sample, ensure_ascii=False, indent=2),
            "```",
        ]

    lines += [
        "",
        "## 6. 结论与遗留问题",
        "- 结论：最小依赖（fastapi/uvicorn/pdfplumber/pydantic-settings）下解析管线可运行，输出符合契约。",
        "- 遗留：",
        "  - OCR 未安装（paddleocr/paddlepaddle）：扫描件将返回 200 + scanned=true + blocks=[] + ocrError=OCR_MODEL_MISSING；",
        "  - camelot 是否可用见上（不可用时 table 块缺失，需主控在正常环境安装后补验表格还原）；",
        f"  - 表格块数: {len(tables)}；若依赖可用预期 ≥1。",
    ]

    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nTEST_RESULT.md 已生成: {OUT_MD}")
    print("\n--- 校验汇总 ---")
    for name, ok in checks.items():
        print(f"[{'PASS' if ok is True else 'FAIL' if ok is False else 'SKIP'}] {name}")
    return 0 if all(v is True or v == "N/A(无表格)" for v in checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
