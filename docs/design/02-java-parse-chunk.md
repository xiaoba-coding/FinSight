# 评审意见逐条回应（R1：19条全部采纳或转发）

**模块A（转发A侧修改，本模块仅对齐接口）**
- A1字段名矛盾[高]→采纳：以公共接口契约为唯一源，线格式"type"↔Java字段blockType(@JsonProperty("type"))↔DB/ES列blockType，parse_result.schema.json单源+契约测试防漂移（覆盖A"统一type→blockType"旧决议）。
- A2标题过严[中]→采纳并转发A放宽（独立行短文本/同字号加粗判标题）；B的levelOf覆盖"第X章节部分篇/（X）/X.Y/X、"，仅兜底非空path、不猜标题。
- A3并发存疑[中]→采纳：max-concurrency=2仅为客户端并发上限，不承诺GIL并行；是否改ProcessPoolExecutor由A定夺。
- A4网关耦合[中]→转发A：/calc、/rerank未部署返503并透传error_code；B以connect-timeout=10s快速失败，不影响/parse。
- A5 ocrError/language[低]→采纳：ParseResult补ocrError区分"模型缺失/空文件"；/parse支持language参数，验收⑦加英文10-K样张。
- A6简历偏差[低]→转发文档侧：简历技术栈改Python微服务栈，评测补"单元格正确率"（本模块不涉及）。

**模块B**
- B1栈回填[高]→采纳：回填仅在标题push时发生（标题自身成父块），非标题块只读栈顶parentId、不动栈；空栈parent=null（伪代码已修正）。
- B2 400与降级矛盾[高]→采纳：异常拆族——PythonParseException(5xx/超时/DataBufferLimit)可重试1次→Tika降级；PythonParseBadRequestException(400含PDF_ENCRYPTED/413)不降级直达死信，透传error_code。
- B3 bbox不落库[中]→采纳：DocumentVector补bbox_x0/y0/x1/y1，支撑"页码+报表位置"溯源。
- B4 scannedMarker空文本[中]→采纳：占位块textContent写文件级提示，scanned=true跳过向量化。
- B5唯一索引[中]→采纳：显式DDL（uk_filemd5_chunkid）与ES清库重建脚本一并交付docs/sql/。
- B6重名/构造器/兜底来源[低]→采纳：ParseException更名ParseContractException；ParseService改构造器注入并同步更新单测，DocumentVector保留JPA必需无参构造器；tikaFallback的headingPath全空，levelOf不参与。

**跨模块**
- C1字段名[高]→同A1：契约单源+联调契约测试。
- C2传输格式[高]→采纳：/parse统一JSON体{"filePath":path}，删除multipart描述，file必填。
- C3死信未落地[高]→采纳：KafkaConfig.addNotRetryableExceptions(PythonParseBadRequestException, ParseContractException)，此两类不再Kafka重试直达DLQ。
- C4配置不一致[中]→采纳：finsight.python-parse.*为唯一配置源，connect-timeout统一10s，键清单含allowed-base-dir，A同源复制。
- C5 413/超限[中]→采纳：Python响应>32MB返413+error_code=RESPONSE_TOO_LARGE，归BadRequest族直达死信（防Tika切碎大表）；DataBufferLimitException归PythonParseException可降级。
- C6幂等[中]→采纳：parseAndSave先deleteByFileMd5后插，配合唯一约束收敛半批残留，纳入验收①。
- C7契约单源闭环[中]→采纳：parse_result.schema.json纳入src/test/resources，新增ParseResult契约反序列化测试，Schema变更须同步测试。

# Java解析集成与层级分块（模块B）

## 1. 模块职责
①将PDF解析从Tika流式抽取切换为调用自建Python微服务(8801)POST /parse，接收version="1.0"标准blocks JSON（type/pageNo/bbox/headingPath/scanned/ocrConfidence/ocrError）；②Java侧层级分块：headingPath为唯一真相，标题栈递归切分、table整体入库、header/footer剔除、15%重叠滑窗，扩展字段（含bbox/scanned）落DocumentVector。不做向量化与检索（下游模块）、不实现Python微服务（仅对接）、不做OCR判定（Python完成）。

## 2. 与外部模块的接口
上游：FileProcessingConsumer(Kafka)改调parseAndSave(fileMd5,filePath,userId,orgTag,isPublic)；旧InputStream签名@Deprecated仅作Tika降级通道。下游：documentVectorRepository.saveAll落库；字段清单交付向量化模块统一落ES mapping（_meta.version=2）。Python对接：PythonParseClient(@Component，WebClient构造器注入)POST {base-url}/parse，JSON体{"filePath":path}，反序列化ParseResult并校验docId==fileMd5且version=="1.0"（违者抛ParseContractException）。异常分族（透传error_code）：PythonParseException(5xx/超时/DataBufferLimit)→重试1次→Tika降级；PythonParseBadRequestException(400业务错/413)→直达死信；ParseContractException(契约违背)→致命直达死信；KafkaConfig.addNotRetryableExceptions(后两类)。

## 3. 实施步骤
**Step0 consumer改造**：涉及src/main/java/com/yizhaoqi/smartpai/consumer/FileProcessingConsumer.java、config/KafkaConfig.java。下载落盘allowed-base-dir（失败抛FileDownloadException杜绝null流转）→调新入口→finally清理；KafkaConfig显式max.poll.interval.ms=900000（覆盖600s全链路预算）并addNotRetryableExceptions(契约/400类)；异常上抛死信file-processing-dlt。
**Step1 模型**：新增model/ParseResult.java、ParseBlock.java；blockType字段@JsonProperty("type")对齐线格式，@JsonIgnoreProperties(ignoreUnknown=true)容忍未知字段。
**Step2 客户端**：
```java
/** 调用/parse解析PDF；5xx/超时重试1次；400抛PythonParseBadRequestException；契约违者抛ParseContractException */
public ParseResult parsePdf(String fileMd5, String filePath) {
    // 1.构造JSON体{"filePath":filePath} 2.POST /parse，read-timeout=180s
    // 3.校验docId==fileMd5、version=="1.0"，违者抛ParseContractException(致命不降级)
    // 4.按error_code分族：5xx/超时→PythonParseException；400→PythonParseBadRequestException
}
```
**Step3 ParseService改造**：src/main/java/com/yizhaoqi/smartpai/service/ParseService.java。构造器注入PythonParseClient（同步更新单测）；主入口先deleteByFileMd5(md5)保证幂等，再try主链路→catch PythonParseException降级tikaParseFallback（headingPath全空、scanned=false、不猜标题）→scanned且blocks空时落"扫描件OCR不可用，待人工核验:{sourceFile}"占位块并跳过向量化→saveAll(hierarchicalChunker.chunk(...))。
**Step4 HierarchicalChunker**（唯一分块实现，禁Python重写，原文不译）：
- levelOf("第X[章节部分篇]")=1、"（X）"=2、"X.Y"=2、"X、"=1，仅对headingPath非空生效；
- 标题栈：新标题level≤栈顶逐层pop至匹配；仅push时回填标题首chunkId为父（空栈parent=null）；非标题块只读栈顶不动栈；
- header/footer剔除；table以textContent=tableMarkdown整体入库（空告警跳过）；正文chunkSize=512、overlap=77、句子边界切；入库前按pageNo、bbox.y0/x0升序排序。
```java
/** 层级分块：标题栈管理、表格整体不切、正文重叠滑窗 */
public List<DocumentVector> chunk(ParseResult r, String md5, String uid, String org, boolean pub) {
    Deque<int[]> stack = new ArrayDeque<>(); // [level,chunkId]标题栈
    for (ParseBlock b : sortByPageAndBbox(r.getBlocks())) { // 显式排序
        if (isHeaderOrFooter(b)) continue;               // 剔除不入库
        if (hasPath(b)) {                                // 标题块：自身成父块
            int lv = levelOf(b.getHeadingPath());
            while (!stack.isEmpty() && stack.peek()[0] >= lv) stack.pop(); // 弹栈防串层
            int pid = stack.isEmpty() ? -1 : stack.peek()[1];             // 空栈保护
            DocumentVector hv = toVector(b, md5, uid, org, pub);
            hv.setParentChunkId(pid); out.add(hv);
            stack.push(new int[]{lv, hv.getChunkId()});  // 回填仅在push处
            continue;
        }
        int pid = stack.isEmpty() ? -1 : stack.peek()[1]; // 非标题只读栈顶
        DocumentVector v = toVector(b, md5, uid, org, pub);
        if ("table".equals(b.getType())) { if (!blank(v)) out.add(v); continue; }
        out.addAll(splitWithOverlap(v, pid));             // 重叠滑窗，父=栈顶
    }
    return out;
}
```
**Step5 DocumentVector**：entity/DocumentVector.java新增blockType/headingPath/pageNo/tableMarkdown(@Lob)/parentChunkId(Integer可空)/scanned/ocrConfidence/bbox_x0~y1；(fileMd5,chunkId)联合唯一，显式DDL（ddl-auto=update不可靠）；ES mapping清单+清库重建脚本交付向量化模块。
**Step6 配置**（application.yml）：
```yaml
finsight:
  python-parse:                 # 唯一配置源，A/B同源
    base-url: http://localhost:8801
    connect-timeout: 10000      # 与A统一
    read-timeout: 180000        # 单次超时，重试1次共≤360s
    retry: 1                    # 仅5xx/超时重试
    max-concurrency: 2          # 客户端上限，不承诺GIL并行
    allowed-base-dir: ${java.io.tmpdir}/finsight-parse  # filePath白名单根
file:
  parsing: { chunk-size: 512, overlap-ratio: 0.15, mode: python } # tika强制降级开关
spring.webflux.client.max-in-memory-size: 32MB  # 单份JSON≤5MB留余量
```

## 4. 验收点
①34份中文半年报全流程（Kafka→落盘→/parse→先删后插分块入库→清理），重复投递幂等无唯一键冲突；②table块textContent=tableMarkdown完整、headingPath全路径"/"分隔、header/footer零入库、bbox可查；③正文chunk≤512、相邻重叠≈77、父链正确（段落不覆盖栈顶）；④停Python→5xx重试1次→Tika降级→DLQ可查；400(PDF_ENCRYPTED)/413→不降级直达死信；OCR_MODEL_MISSING→scanned占位块（含文件级提示）入库且跳过向量化；⑤docId≠fileMd5或version≠1.0→ParseContractException直达死信；⑥单测：四类标题、弹栈、滑窗、push回填/空栈保护、ParseResult契约反序列化测试；⑦英文10-K样张1份走通/parse(language=en)并入库；⑧配置键与A同源无漂移。

## 5. 风险与假设
风险①PaddleOCR慢/坐标漂移→180s+重试1次，仍失败降级Tika不丢任务；②Camelot合并单元格错列→表格整体入库+检索粗排兜底，以FinAR-Bench GT量化；③标题误判→Python侧放宽（同字号加粗/独立行）为第一防线，B仅兜底空值不猜标题；④Python未部署→mode=tika强制降级；⑤ES mapping变更→交付清库重建脚本+显式DDL；⑥600s预算贴poll上限→max.poll.interval.ms=900000+死信兜底；⑦/calc、/rerank未部署返503不影响/parse（connect-timeout快速失败）。假设：bbox为pt左上原点、pageNo物理1基、headingPath全路径"/"分隔空为""、version="1.0"、单份JSON≤5MB、年报纵向版面。
