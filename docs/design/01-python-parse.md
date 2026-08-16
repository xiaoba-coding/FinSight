# Python解析微服务（parse-service，端口8801）

## 1. 模块职责
本模块为FinSight RAG的PDF解析层：将年报PDF转为契约统一JSON（paragraph/table/header/footer块，含bbox、headingPath、tableMarkdown），供Java端分块入库；并以8801网关挂载/parse（本模块实现）、/calc、/rerank（仅转发，实现归问答、检索模块）。不做分块、向量化、检索与入库；扫描件仅PaddleOCR兜底，不做版面语义理解与数值校验。

## 2. 与外部模块的接口
输入：POST /parse，JSON体{"filePath":必填,"sourceFile":可选,"language":"auto|zh|en"}（统一JSON体，废弃multipart描述）；filePath须位于allowed-base-dir白名单内（realpath+前缀校验防路径穿越）。输出契约JSON：顶层docId=fileMd5、sourceFile、totalPages、version="1.0"、scanned、ocrConfidence、ocrError(string|null)；blocks七字段blockId/blockType/pageNo/text/tableMarkdown/headingPath/bbox，OCR块归paragraph，headingPath无标题为""，按(pageNo,阅读顺序)排序，bbox单位pt左上原点。唯一契约源python/parse-service/schemas/parse_result.schema.json：字段名在Schema中锁定blockType，A侧pydantic模型由Schema生成并断言测试，B侧ParseBlock以@JsonProperty("blockType")对齐，Schema纳入B测试资源做反序列化契约测试防漂移。错误契约：400（PARSE_UNSUPPORTED/PDF_ENCRYPTED/TABLE_PARSE_FAILED）不可重试、错误体含error_code与message，Java不降级Tika、标记失败并注册KafkaConfig addNotRetryableExceptions直达死信；OCR_MODEL_MISSING返200+scanned=true+空blocks+ocrError（B显式建模区分模型缺失与空文件）；仅5xx/超时重试1次后降级Tika置degraded。Java对接：ParseService（src/main/java/com/yizhaoqi/smartpai/service/ParseService.java）签名不变，注入PythonParseClient（WebClient，配置finsight.python-parse.{base-url,connect-timeout=5s,read-timeout=180s,retry=1,max-concurrency=2,allowed-base-dir}）；table块以tableMarkdown为textContent（空则告警跳过），header/footer跳过。

## 3. 实施步骤
步骤1 FastAPI骨架（python/parse-service/app/main.py、api/routes.py、core/config.py、requirements.txt）：uvicorn --port 8801 --workers 1；解析提交ProcessPoolExecutor(max_workers=2)绕GIL，并发2真实生效；/calc、/rerank仅注册代理（各自超时60s/30s，4xx原样透传、5xx包装502，模块未部署返503 SERVICE_UNAVAILABLE，不影响/parse）。
```python
"""FinSight解析微服务入口：/parse本模块实现，/calc、/rerank挂载转发"""
@router.post("/parse")
async def parse(req: ParseRequest):
    # 1. realpath校验filePath位于allowed-base-dir白名单，防路径穿越
    # 2. ProcessPoolExecutor(2)提交ParsePipeline.run，避免GIL串行
    # 3. 异常映射错误码：400不可重试，5xx可重试
```
步骤2 文本与坐标（app/parsers/text_parser.py）：TextExtractor.extract(page)->List[Line]，extract_words(x_tolerance=2)按top聚类成行；双栏按x坐标分栏（列距>50pt），栏内(top升,x0升)重排恢复阅读顺序；逐方法中文注释标注参数/返回/异常。
步骤3 表格（app/parsers/table_parser.py）：TableParser.parse(page,bbox)->TableResult：lattice优先，rows==0自动退stream(edge_tol=200)；合并单元格标rowspan/colspan；首行非数值占比>0.6判表头并记header_row；Markdown每行|数量一致，保证tableMarkdown非空。
步骤4 版面与标题（app/parsers/layout_parser.py）：按(pageNo,top,left)排序，重叠"先整体后内部"；标题判定放宽：字号>正文1.3倍或加粗或独立行短文本匹配章节模式（正则兼容"1、""1.1""第X章/节/部分/篇"），与B levelOf覆盖对齐；栈式生成headingPath：更深push、同级/浅级先pop再push，空栈保护；y<50或y>页高-50短文本标header/footer剔除。
步骤5 OCR（app/parsers/ocr_parser.py）：字符数<20且图片数>0判扫描页；按language选模型（zh用lang='ch'、en用lang='en'、auto按字符占比检测），按box(y,x)排序重组行，bbox取外接矩形，置信度<0.6丢弃；OCR块type=paragraph，顶层scanned=true、ocrConfidence=平均置信度；模型缺失抛OCR_MODEL_MISSING转200+空blocks+ocrError。
步骤6 组装（app/schemas/parse_result.py、app/service/parse_pipeline.py）：ParsePipeline.run(file_path)->dict：文本+表格+OCR块→版面排序→标题栈→blockId连续b-001…→输出契约JSON；预估体积>28MB告警，StreamingResponse流式输出，避免Java侧>32MB整包缓冲。
参数配置（application.yml，值以A为唯一源，B从A复制）：
```yaml
finsight:
  python-parse:
    base-url: http://127.0.0.1:8801
    connect-timeout: 5s
    read-timeout: 180s   # 单份<120s，180s安全上限
    retry: 1             # 仅5xx/超时，400不重试
    max-concurrency: 2
    allowed-base-dir: /data/finsight/tmp
```
依赖pdfplumber、camelot-py[cv]、paddleocr+paddlepaddle、fastapi、uvicorn、pydantic-settings；Docker：python:3.10-slim预装ghostscript与中文字体；单份JSON<5MB（34份实测约1.2MB）。

## 4. 验收点
① 中文半年报JSON符合Schema，table块tableMarkdown非空且每行|数量一致；② 表格还原F1与单元格数值正确率≥阈值（对照FinAR-Bench GT）；③ 扫描样张type=paragraph、scanned=true、ocrConfidence≥0.85、OCR字符准确率≥85%，英文10-K样张同测；④ headingPath与目录一致，页眉页脚剔除；⑤ 并发2提交总耗时≤串行1.6倍，34份连续解析无OOM、单份<120s；⑥ 与Java联调：JSON体对接、blockType入库、table不切分、header/footer跳过；⑦ 错误契约：加密PDF返400+PDF_ENCRYPTED不降级、Kafka不重试直达死信；OCR模型缺失返200+空blocks+ocrError；5xx重试1次后降级Tika；⑧ 幂等：同文件两次解析输出一致，契约测试（Schema校验）通过；⑨ language三模式（zh/en/auto）样张各通过。

## 5. 风险与假设
① Camelot依赖ghostscript/opencv，生产走Docker（Windows易报错）；② 合并单元格与跨页表格重建可能错位，以表格还原F1+单元格正确率持续回归；③ PaddleOCR模型首次联网下载，离线抛OCR_MODEL_MISSING转200+空blocks提示人工核验；④ 双栏/不规则版面排序误差，以解析评测迭代；⑤ ProcessPoolExecutor内存随并发增长，超预算降Semaphore(1)串行并提示；⑥ Kafka侧max.poll.interval>600s并配死信topic（归模块B）。

## 6. R1评审逐条回应
模块A：①高-字段名：采纳，Schema锁定blockType为唯一字段名，B改@JsonProperty("blockType")并加契约测试防漂移；②中-标题过严：采纳，放宽为字号/加粗/独立行章节模式三条件取或，正则兼容"1、"与"第X章/节/部分/篇"，与B levelOf对齐；③中-并发：采纳，改ProcessPoolExecutor(2)绕GIL，验收口径改"总耗时≤串行1.6倍"；④中-网关耦合：采纳，/calc、/rerank为独立代理路由，定各自超时、错误码透传与未部署503，不影响/parse可用性；⑤低-ocrError：采纳，列入契约并要求B显式建模，language透传auto，增补英文10-K验收；⑥低-简历偏差：采纳，简历补Python微服务架构（PDFBox降为备选），验收增补单元格数值正确率。跨模块：①高-字段名与传输格式：采纳，blockType单源+统一JSON体、删multipart描述；②高-直达死信：采纳，400契约错在B侧addNotRetryableExceptions注册，A错误码不可重试口径配合；③中-配置不一致：采纳，connect-timeout统一5s、配置清单补allowed-base-dir，值以A为唯一源；④中-413链路：采纳，A流式响应+28MB预检告警，Java侧DataBufferLimitException归不可重试标记失败不降级；⑤中-幂等：采纳，A保证同文件确定性输出（docId=fileMd5），B按fileMd5先删后插；⑥中-契约单源闭环：采纳，A的pydantic模型对Schema断言，B将Schema纳入测试资源做反序列化契约测试。B侧自身问题（栈回填、异常族拆分、bbox落库等）归模块B修订，A已在本稿对齐其对外契约。
