"""解析服务测试：契约断言 + 端到端解析 + 路由冒烟。

运行：python -m pytest（在 python/parse-service 目录下）
说明：
- 样本 PDF 取自 ../data/pdf（glob 定位中文文件名，优先选"摘要"小文件提速）；
- camelot 不可用时表格相关断言自动跳过（任务允许依赖缺失降级）；
- HTTP 冒烟用 ThreadPoolExecutor 替换进程池（pytest 环境下 Windows spawn 会
  重入 pytest 入口，进程池仅在生产 uvicorn 运行下启用）。
"""
from __future__ import annotations

import glob
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.exceptions import ParseUnsupportedError
from app.parsers.table_parser import CAMELOT_AVAILABLE
from app.schemas.parse_result import ParseResult, assert_models_match_schema
from app.service.parse_pipeline import ParsePipeline

ROOT = Path(__file__).resolve().parents[3]  # PaiSmart-main（tests -> parse-service -> python -> 根）
PDF_DIR = ROOT / "data" / "pdf"


def _pick_sample() -> str:
    """选样本：优先"摘要"小文件（解析快），否则取 glob 排序第一个。"""
    files = sorted(glob.glob(str(PDF_DIR / "*.pdf")))
    assert files, f"data/pdf 下无 PDF 样本: {PDF_DIR}"
    for f in files:
        if "摘要" in Path(f).name:
            return f
    return files[0]


SAMPLE = _pick_sample()


# ----------------------------------------------------------------------
# 契约测试：pydantic 模型与唯一契约源 Schema 一致
# ----------------------------------------------------------------------
def test_schema_contract():
    """A 侧 pydantic 模型与 schemas/parse_result.schema.json 字段一致（防漂移）。"""
    assert_models_match_schema()


# ----------------------------------------------------------------------
# 端到端解析
# ----------------------------------------------------------------------
def test_parse_result_structure():
    """端到端：ParsePipeline.run 输出符合契约 JSON 结构。"""
    result = ParsePipeline().run(SAMPLE)
    # 顶层契约
    assert re.fullmatch(r"[0-9a-f]{32}", result["docId"]), "docId 应为 32 位小写 md5"
    assert result["version"] == "1.0"
    assert result["totalPages"] > 0
    assert isinstance(result["scanned"], bool)
    assert isinstance(result["ocrConfidence"], (float, type(None)))
    assert isinstance(result["ocrError"], (str, type(None)))
    assert result["blocks"], "blocks 不应为空"

    # pydantic 契约校验（extra=forbid：多余字段即失败）
    model = ParseResult.model_validate(result)
    assert len(model.blocks) == len(result["blocks"])

    # blockId 连续 b-001… 且唯一
    ids = [b["blockId"] for b in result["blocks"]]
    assert len(set(ids)) == len(ids), "blockId 应唯一"
    assert ids == [f"b-{i:03d}" for i in range(1, len(ids) + 1)], "blockId 应连续 b-001…"

    # blockType 合法值
    valid_types = {"paragraph", "table", "header", "footer"}
    assert all(b["blockType"] in valid_types for b in result["blocks"]), "blockType 非法"

    # bbox 四字段齐全
    for b in result["blocks"]:
        assert set(b["bbox"]) == {"x0", "y0", "x1", "y1"}, "bbox 缺字段"
        assert isinstance(b["headingPath"], str), "headingPath 应为字符串"


def test_table_markdown_consistency():
    """表格块：tableMarkdown 非空且每行 | 数量一致（camelot 可用时）。"""
    result = ParsePipeline().run(SAMPLE)
    tables = [b for b in result["blocks"] if b["blockType"] == "table"]
    if not CAMELOT_AVAILABLE:
        pytest.skip("camelot 未安装，表格解析降级（table 块缺失）")
    assert tables, "camelot 可用时样本应识别出至少 1 张表格"
    for t in tables:
        assert t["tableMarkdown"], "tableMarkdown 不应为空"
        rows = [ln for ln in t["tableMarkdown"].splitlines() if ln.startswith("|")]
        assert len(rows) >= 2, "表格至少应有表头+数据行"
        col_counts = {r.count("|") for r in rows}
        assert len(col_counts) == 1, f"每行 | 数量应一致: {col_counts}"


def test_heading_path_and_header_footer():
    """headingPath 应为 '/' 分隔路径；页眉页脚应被剔除（抽样页）。"""
    result = ParsePipeline().run(SAMPLE)
    for b in result["blocks"]:
        hp = b["headingPath"]
        assert "//" not in hp, "headingPath 不应有空段"
    # 页眉页脚剔除：块 bbox 不应贴页顶/页底且文本为短文本
    page_heights = _page_heights(SAMPLE)
    for b in result["blocks"]:
        h = page_heights.get(b["pageNo"])
        if h is None:
            continue
        if b["bbox"]["y0"] < 50.0 or b["bbox"]["y1"] > h - 50.0:
            assert len(b["text"]) >= 50 or b["blockType"] == "table", \
                f"贴边短文本应被剔除: page={b['pageNo']} text={b['text'][:40]!r}"


def _page_heights(pdf_path: str) -> dict:
    """读取样本各页高度（pt）。"""
    import pdfplumber

    heights = {}
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            heights[i] = page.height
    return heights


# ----------------------------------------------------------------------
# 路径白名单（防路径穿越）
# ----------------------------------------------------------------------
def test_allowed_path_whitelist():
    """白名单校验：允许目录内通过，目录外/穿越路径拒绝。"""
    from app.api.routes import _check_allowed_path

    settings = get_settings()
    settings.add_allowed_base_dir(str(PDF_DIR))
    # 合法路径
    resolved = _check_allowed_path(SAMPLE, settings.allowed_base_dirs)
    assert Path(resolved).is_file()
    # 白名单外
    with pytest.raises(ParseUnsupportedError):
        _check_allowed_path(str(ROOT / "README.md"), settings.allowed_base_dirs)
    # 路径穿越（resolve 后越界）
    evil = str(PDF_DIR / ".." / ".." / "README.md")
    with pytest.raises(ParseUnsupportedError):
        _check_allowed_path(evil, settings.allowed_base_dirs)


# ----------------------------------------------------------------------
# HTTP 冒烟：/parse 200、/calc /rerank 503（未部署）
# ----------------------------------------------------------------------
def test_idempotent():
    """幂等（验收点⑧）：同文件两次解析 docId 与 blocks 完全一致。"""
    r1 = ParsePipeline().run(SAMPLE)
    r2 = ParsePipeline().run(SAMPLE)
    assert r1["docId"] == r2["docId"], "docId=fileMd5 应幂等"
    assert r1["blocks"] == r2["blocks"], "同文件两次解析输出应一致"


def test_unsupported_and_encrypted():
    """错误契约：非 PDF → 400 PARSE_UNSUPPORTED；加密 PDF → 400 PDF_ENCRYPTED。"""
    import pypdf

    from app.exceptions import ParseUnsupportedError, PdfEncryptedError

    # 非 PDF 文件
    with pytest.raises(ParseUnsupportedError):
        ParsePipeline().run(str(ROOT / "README.md"))

    # 加密 PDF 副本（pypdf 生成，写 workspace 临时目录）
    tmp_dir = ROOT / "python" / "parse-service" / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    enc_path = tmp_dir / "encrypted_sample.pdf"
    reader = pypdf.PdfReader(SAMPLE)
    writer = pypdf.PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("secret-pwd")
    with open(enc_path, "wb") as f:
        writer.write(f)
    try:
        with pytest.raises(PdfEncryptedError):
            ParsePipeline().run(str(enc_path))
    finally:
        enc_path.unlink(missing_ok=True)


def test_detect_columns_unit():
    """双栏检测：列距>50pt 且两侧 word 数>=4 时分为两栏，栏内按 (top,x0) 重排。"""
    from app.parsers.text_parser import TextExtractor

    words = []
    # 左栏 6 个 word（x0≈60），右栏 6 个 word（x0≈350），中间空隙 ~250pt
    for i, top in enumerate([100.0, 120.0, 140.0, 160.0, 180.0, 200.0]):
        words.append({"text": "左", "x0": 60.0, "x1": 70.0, "top": top, "bottom": top + 12.0,
                      "size": 10.0, "fontname": "SimSun"})
    for i, top in enumerate([100.0, 120.0, 140.0, 160.0, 180.0, 200.0]):
        words.append({"text": "右", "x0": 350.0, "x1": 360.0, "top": top, "bottom": top + 12.0,
                      "size": 10.0, "fontname": "SimSun"})
    cols = TextExtractor()._detect_columns(words)
    assert len(cols) == 2, "应检测为双栏"
    # 左栏全部在前（阅读顺序：左栏行 → 右栏行）
    assert all(w["x0"] < 200 for w in cols[0])
    assert all(w["x0"] >= 200 for w in cols[1])

    # 单栏（word 均匀分布，无 >50pt 大间隙）不分栏
    words2 = [dict(w, x0=60.0 + i * 20.0, x1=70.0 + i * 20.0) for i, w in enumerate(words)]
    assert len(TextExtractor()._detect_columns(words2)) == 1, "单栏不应分栏"


def test_http_endpoints():
    """TestClient 冒烟：/parse 契约响应、代理 503、白名单外 400。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import router

    settings = get_settings()
    settings.add_allowed_base_dir(str(PDF_DIR))
    # 独立 app：不触发 lifespan（避免 pytest 下 Windows spawn 重入 pytest 入口），
    # 手动注入线程池替代生产进程池，仅验证路由/契约行为
    test_app = FastAPI()
    test_app.include_router(router)
    test_app.state.executor = ThreadPoolExecutor(max_workers=2)
    client = TestClient(test_app)
    try:
        # 代理未部署 → 503 SERVICE_UNAVAILABLE
        r = client.post("/calc", json={"program": [], "tables": {}})
        assert r.status_code == 503
        assert r.json()["error_code"] == "SERVICE_UNAVAILABLE"
        r = client.post("/rerank", json={"query": "x", "docs": []})
        assert r.status_code == 503

        # 白名单外 → 400 PARSE_UNSUPPORTED
        r = client.post("/parse", json={"filePath": str(ROOT / "README.md")})
        assert r.status_code == 400
        assert r.json()["error_code"] == "PARSE_UNSUPPORTED"

        # 白名单内 → 200 契约 JSON
        r = client.post("/parse", json={
            "filePath": SAMPLE, "sourceFile": Path(SAMPLE).name, "language": "auto",
        })
        assert r.status_code == 200
        data = r.json()
        assert data["version"] == "1.0"
        assert data["totalPages"] > 0
        assert data["blocks"]
    finally:
        client.close()
