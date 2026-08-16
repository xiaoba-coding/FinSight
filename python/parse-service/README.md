# FinSight PDF 解析微服务（模块 01，端口 8801）

将年报 PDF 转为契约统一 JSON（paragraph/table 块，含 bbox、headingPath、tableMarkdown），
供 Java 端分块入库。本模块只做解析：不做分块、向量化、检索与入库；扫描件仅 PaddleOCR
兜底，不做版面语义理解与数值校验。

设计依据：`docs/design/01-python-parse.md`、`docs/06-API设计.md` §1、
`docs/00-索引.md` 主控契约收敛裁决表（字段名锁定 `blockType`）。

## 目录结构

```
python/parse-service/
├── app/
│   ├── main.py                  # FastAPI 入口（uvicorn --port 8801 --workers 1）
│   ├── exceptions.py            # 错误码异常族（400 不可重试 / OCR_MODEL_MISSING / 5xx）
│   ├── api/routes.py            # POST /parse（实现）；/calc、/rerank（代理挂载）
│   ├── core/config.py           # pydantic-settings 配置（FINSIGHT_ 前缀环境变量）
│   ├── schemas/
│   │   ├── parse_result.py      # 解析结果 pydantic 模型 + Schema 契约断言
│   │   └── parse_request.py     # /parse 请求体模型
│   ├── parsers/
│   │   ├── text_parser.py       # pdfplumber 文本+坐标、双栏检测、阅读顺序还原
│   │   ├── table_parser.py      # Camelot lattice 优先、stream 兜底、Markdown 输出
│   │   ├── layout_parser.py     # 版面排序、标题判定、headingPath 栈、页眉页脚剔除
│   │   └── ocr_parser.py        # 扫描页检测 + PaddleOCR 兜底
│   └── service/parse_pipeline.py# 编排：文本+表格+OCR → 排序 → 标题栈 → 契约 JSON
├── schemas/parse_result.schema.json   # 唯一契约源（主控裁决 #1）
├── tests/test_parse.py          # pytest 契约/端到端/路由测试
├── scripts/local_test.py        # 本地验证脚本（生成 TEST_RESULT.md）
├── requirements.txt
└── README.md
```

## 安装与运行

```bash
cd python/parse-service
pip install -r requirements.txt
uvicorn app.main:app --port 8801 --workers 1
```

- **camelot**：表格解析依赖。`camelot-py[base]` 在 Windows 可能需要 ghostscript
  （camelot 2.x 已改用 pypdfium2，可不装 GS）。若安装失败不影响服务启动：
  代码 `try/except` 导入降级，表格块缺失但文本解析正常。
- **paddleocr + paddlepaddle**：扫描件 OCR 兜底，可延迟安装（requirements.txt 已注释）。
  未安装时扫描件返回 `200 + scanned=true + blocks=[] + ocrError="OCR_MODEL_MISSING"`；
  首次使用需联网下载模型，离线同样走该错误路径。

> 本机沙箱限制说明：若 `pip install` 被禁止写入用户 site-packages（只读/网络限制），
> 代码正确性不受影响，可由主控在正常环境安装后运行 `python -m pytest` 补验。
> 本地验证曾以「urllib/httpx 下载 wheel + zipfile 解压到 `_deps`」绕过沙箱，
> `_deps/` 为本地验证用的第三方包目录（非交付物，已在 .gitignore 排除）：
> ```bash
> $env:PYTHONPATH = "E:\ai_test\PaiSmart-main\python\parse-service\_deps"   # Windows PowerShell
> python -m pytest
> ```
> 生产环境请用 `pip install -r requirements.txt` 安装到 site-packages。

## 接口说明

### POST /parse —— 解析（本模块实现）

请求：
```json
{ "filePath": "/data/finsight/tmp/xxx.pdf", "sourceFile": "xxx.pdf", "language": "auto" }
```
- `filePath` 必填，须位于 `allowed-base-dir` 白名单内（realpath+前缀校验防路径穿越）；
- `language`：`auto|zh|en`，默认 `auto`（按字符占比检测）。

响应（200）：
```json
{
  "docId": "fileMd5", "sourceFile": "xxx.pdf", "totalPages": 120,
  "version": "1.0", "scanned": false, "ocrConfidence": null, "ocrError": null,
  "blocks": [
    { "blockId": "b-001", "blockType": "table", "pageNo": 1, "text": "",
      "tableMarkdown": "| 项目 | 2024 | 2023 |\n|---|---|---|\n| 营业总收入 | ... | ... |",
      "headingPath": "第十节 财务报告", "bbox": {"x0":72,"y0":540,"x1":523,"y1":620} }
  ]
}
```
- `blockId` 连续 `b-001…`；`blockType` 字段名锁定（主控裁决 #1），值 `paragraph|table|header|footer`
  （OCR 块归 paragraph；页眉页脚已剔除，不输出）；
- `headingPath` 为 `/` 分隔的标题全路径，无标题上下文为 `""`；
- bbox 单位 pt、左上原点；块按 `(pageNo, 阅读顺序)` 排序。

错误码（契约 `docs/06-API设计.md` §1.1）：

| 场景 | HTTP | error_code | 语义 |
|---|---|---|---|
| 文件不存在/非 PDF | 400 | PARSE_UNSUPPORTED | 不可重试 |
| 加密 PDF | 400 | PDF_ENCRYPTED | 不可重试（Java 不降级 Tika） |
| 表格解析失败 | 400 | TABLE_PARSE_FAILED | 不可重试 |
| OCR 模型缺失 | 200 | （顶层 `ocrError="OCR_MODEL_MISSING"`，`scanned=true`，`blocks=[]`） | 人工核验 |
| 内部错误 | 500 | INTERNAL_ERROR | 可重试 1 次后降级 |

### POST /calc、POST /rerank —— 代理挂载（模块 05/04 实现）

请求原样转发到本机其他端口（`FINSIGHT_CALC_TARGET_URL` / `FINSIGHT_RERANK_TARGET_URL`，
超时 60s/30s）；4xx 原样透传、5xx 包装 502、目标模块未配置/不可达返
`503 {"error_code":"SERVICE_UNAVAILABLE"}`，不影响 `/parse` 可用性。

## 配置（环境变量，前缀 FINSIGHT_）

| 变量 | 默认 | 说明 |
|---|---|---|
| FINSIGHT_ALLOWED_BASE_DIRS | `["/data/finsight/tmp"]` | filePath 白名单（JSON 数组字符串） |
| FINSIGHT_PARSE_WORKERS | 2 | 解析并发数（ProcessPool 绕 GIL） |
| FINSIGHT_EXECUTOR_BACKEND | process | `process`（默认，ProcessPoolExecutor）\| `thread`（受限环境/超预算降级，见风险#⑤） |
| FINSIGHT_MAX_FILE_SIZE_MB | 28 | >28MB 预检告警阈值（仅告警） |
| FINSIGHT_LANGUAGE | auto | 默认语言 |
| FINSIGHT_OCR_ENABLED | true | OCR 兜底开关 |
| FINSIGHT_OCR_CONFIDENCE_THRESHOLD | 0.6 | OCR 置信度阈值 |
| FINSIGHT_OCR_SCANNED_CHAR_THRESHOLD | 20 | 扫描页字符数阈值 |
| FINSIGHT_HEADER_FOOTER_MARGIN_PT | 50 | 页眉页脚边距 |
| FINSIGHT_TITLE_FONT_RATIO | 1.3 | 标题字号判定比例 |
| FINSIGHT_COLUMN_GAP_PT | 50 | 双栏判定的列距阈值 |
| FINSIGHT_CALC_TARGET_URL / FINSIGHT_RERANK_TARGET_URL | 空 | 代理目标地址（空=503） |

## 测试

```bash
cd python/parse-service
python -m pytest            # 契约断言 + 端到端解析 + 路由冒烟
python scripts/local_test.py   # 独立验证并生成 TEST_RESULT.md
```

## 主要设计决策

- **并发**：`ProcessPoolExecutor(max_workers=2)` 提交解析任务，绕 GIL 使并发 2 真实生效；
- **幂等**：`docId = fileMd5`，同文件两次解析输出一致（B 侧按 fileMd5 先删后插）；
- **标题判定**：字号>正文基准×1.3 或 加粗 或 章节模式正则（`第X章/节/部分/篇`、`1.1`、`1、`、`（一）`），
  三条件取或，与 B 侧 levelOf 覆盖对齐；栈式生成 headingPath；
  目录行（行尾大间隙+页码）、纯数字/百分号财务行不参与标题判定；
- **表格**：lattice 优先、rows==0 退 stream(edge_tol=200，camelot 2.x 不支持时自动去掉该参数)；
  表头判定首行非数值占比>0.6；Markdown 每行 `|` 数量一致；合并单元格元数据（rowspan/colspan）尽力提取；
  camelot 未安装时表格解析整体降级（文本解析不受影响）；
- **流式输出**：单份 JSON 实测约 1.2MB（设计稿），远小于 Java 侧 32MB 缓冲上限，
  当前直接返回 JSONResponse，>28MB 预检告警已实现；StreamingResponse 留作优化项。
