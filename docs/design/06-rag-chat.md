# RAG问答改造（模块B）设计稿修订

【评审回应】(15条全部采纳)

**模块A相关（B侧对齐）**
- A-高1 分类入口三处不一：采纳。B调用点统一为`CalcService.classify(String question)`（A薄委托实现），步骤1伪代码同步修改；B从不二次分类，亦无"calculate内分类"环节。
- A-中 步骤2不可照写：采纳，移交A补`validate(String)`签名与complete()示例；B仅依赖`CalcService.calculate(CalcRequest)→CalcResult`，签名不变。
- A-中 FinQA op覆盖不足：采纳，移交A补FinQA op→白名单映射表；B按公共契约扩展op白名单，op校验归A。
- A-中 period归一未细化：采纳，移交A补归一词典；B的lookup取数依赖归一后period，不自行解析。
- A-低 适配器落位/retry键/注册表：采纳，移交A处理；B不新增同类键。

**模块B相关**
- B-高1 WS事件兼容：采纳。completion保留`status:"finished"`；error事件同发`message`+`error`字段；列入验收⑤。
- B-中2 指代重写：采纳。归B步骤6：触发=含指代词且最近历史有type=calc条目；复用A的`rewriteProgram`，失败降级QA；重写仅改program、不重新分类，分类仍一次。
- B-中3 历史schema：采纳。升级`Map<String,Object>`+JSON序列化，calc条目存result/unit/steps/program；get/updateConversationHistory改ObjectMapper读写并兼容旧String条目。
- B-中4 refStart/refEnd/noResultText：采纳。标注废弃保留兼容默认值，新链路不再使用；rules覆盖时移除引用，不留死配置。
- B-低5 截断冲突：采纳。表格豁免300字符截断、按表格行边界截断；chunk过渡期同发type/content/chunk并注明新旧语义；calc分支先发`{type:"status"}`渐进提示，降级转QA用普通chunk流。

**跨模块接口**
- 高1 steps结构：采纳。四端统一`steps:[{step,value,unit}]`，顶层unit保留兜底；通知A按此修订#12。
- 中2 重试口径：采纳。统一CalcService：连接/超时类失败重试1次；语义失败（除零、校验失败）不重试，calculable=false透传message；B不重试。
- 中3 同表chunk：采纳。改按(fileMd5,tableName)以pageNo排序拼接重建完整表格（表头仅取首个chunk、值行合并去重）后入库。
- 中4 message透传：采纳。降级文案=固定前缀+`CalcResult.message`，可解释失败不截断。
- 低5 简历：维持上轮移交结论，解析栈口径由文档负责人核对定稿。

【修订后设计稿全文】

# RAG问答改造

## 1. 模块职责
改造ChatHandler为FinSight审计问答链路：负责processMessage意图分流（全链路仅一次分类）、证据上下文组装与引用溯源、置信度阈值过滤、QA与calc双分支编排、WS流式输出与历史持久化。不做：PDF解析/分块/向量化/检索/精排（归模块1-4）、分类与计算执行（归模块A），不直连8801。

## 2. 与外部模块的接口
- 输入：processMessage(query,userId,session)入口不变；searchWithPermission(query,userId,5)；SearchResult新增五字段(pageNo/blockType/tableMarkdown/headingPath/parentChunkId)+rerankScore（填充方=检索模块）；Recall@10由检索k=10中间接口供评测；Redis conversation:{id}。
- 输出WS事件：{type:"chunk",content,chunk(过渡期)}；{type:"status",message}；{type:"calc",msgId,calculable,result,unit,steps:[{step,value,unit}],message}；{type:"citation",msgId,citations:[{chunkId,fileMd5,fileName,pageNo,headingPath,blockType,snippet≤200,score}]}；{type:"completion",msgId,status:"finished"}；{type:"error",message,error}。
- A门面：CalcService.classify(String question)（唯一调用点）与calculate(CalcRequest{question,evidences})；EvidenceDTO含tableName；CalcResult五字段{calculable,message,value,unit,processSteps}；rewriteProgram(question,program)供指代重写。

## 3. 实施步骤
### 步骤1 意图分流
文件：service/ChatHandler.java。classify为纯规则（词典：同比|增长|占比|ROE|毛利率|合计|差额|万元|亿元|倍，删宽词"率"），无LLM兜底。
```java
// 入口分流：全链路仅此一次分类，杜绝双分类
CalcIntent intent = CalcService.classify(question); // A单点，薄委托实现
if (intent == CalcIntent.CALC) { handleCalc(q, uid, s); } // 计算分支
else { handleQA(q, uid, s); }                             // 问答分支(含降级直答)
```
### 步骤2 计算分支编排
文件：service/ChatHandler.java。检索table块→同(fileMd5,tableName)按pageNo排序拼接重建完整表格（表头仅取首个chunk，值行合并去重）→EvidenceDTO{tableName=headingPath末段归一}→calculate→isCalculable()为false转QA。
```java
private void handleCalc(String q, String uid, WebSocketSession s) {
    List<SearchResult> hits = search.searchWithPermission(q, uid, 5);
    List<EvidenceDTO> evs = rebuildTables(hits); // 跨chunk拼接，防lookup取数失败
    send(s, "status", Map.of("message", "正在调用计算引擎…")); // 渐进反馈
    CalcResult r = calcService.calculate(new CalcRequest(q, evs)); // 连接类重试1次归A
    if (!r.isCalculable()) { downgradeToQa(s, r); return; } // 前缀+"无法确定性计算:"+r.message
    send(s, "calc", Map.of("msgId", msgId, "result", r.getValue(), "unit", r.getUnit(),
        "steps", r.getProcessSteps())); // 四端统一{step,value,unit}
    send(s, "completion", Map.of("msgId", msgId, "status", "finished")); // 兼容前端
}
```
### 步骤3 上下文与引用溯源
文件：ChatHandler.java、entity/SearchResult.java、application.yml。正文截断300字符(MAX_SNIPPET_LEN)，表格豁免按行边界截断；引用[来源#n:文件名(第x页/表名)]；回答后正则校验引用，缺失补注并统计缺失率供评测；prompt按证据语言作答。
```yaml
ai:
  prompt:
    rules: |  # 覆盖现有ai.prompt.rules；refStart/refEnd/noResultText废弃(保留兼容)
      1. 基于证据作答，语言与证据一致(中文年报用中文、英文10-K用英文)。
      2. 表格按Markdown原文引用不改写数值；每句结论附[来源#n:文件名(第x页/表名)]。
      3. 无证据不得编造；数值计算交计算引擎，不心算。
  qa:
    rerank-threshold: 0.5  # 精排分低于此视为依据不足
```
### 步骤4 阈值过滤与双分支空集
文件：ChatHandler.java（内聚，不新建类）。QA分支过滤后空集→直答+前缀「依据不足，以下回答仅供参考(无来源)」，豁免引用；calc分支证据空/滤空→转QA注明"无法确定性计算:{message}"；error仅用于服务异常。
### 步骤5 WS协议与前端适配
文件：ChatHandler.java、views/chat/modules/chat-message.vue、input-box.vue。completion保留status:"finished"保证前端loading推进；error同发error字段；citation数组+msgId；calc卡片逐行渲染step/value/unit；chunk过渡期同发type/content/chunk，前端按data.type分派；calc分支不发chunk（status→calc→completion）。
### 步骤6 指代重写与历史持久化
文件：ChatHandler.java。指代触发=问题含指代词（它|该指标|同上|那…年）且最近历史有type=calc条目→calcService.rewriteProgram(question,program)，失败降级QA；重写仅改program不重新分类。历史升级Map<String,Object>JSON序列化：calc条目{type,role,content,result,unit,steps,program}；get/updateConversationHistory改ObjectMapper读写并兼容旧String条目；buildMessages仅取role/content；≤20条截断不变。

## 4. 验收点
① 计算问题先检索后执行（停ES时calc不发）；② "2023年营业总收入同比增长多少"返回calc事件：result+unit+steps[{step,value,unit}]，全程无LLM数值输出；③ QA每句附[来源#n:…]，表格为Markdown原文且跨chunk表拼接完整；④ 精排分均<0.5时：QA直答带"依据不足/无来源"、calc转QA带"无法确定性计算:{message}"；⑤ completion带status:"finished"前端loading推进正常，error事件触发错误态；⑥ 指代用例"它的营业总收入是多少"触发重写并执行成功，失败降级QA；⑦ 历史按type回放含calc步骤，旧String条目兼容可读；⑧ 前端渲染全部事件，旧chunk格式兼容。

## 5. 风险与假设
风险：A交付延迟→B先以stub联调WS协议；8801不可用→A连接类重试1次后calculable=false，B转QA透传message（不做四则兜底）；跨页表头变化→拼接以pageNo+headingPath为序、表头取首个chunk，偏差计入解析评测；OCR扫描件pageNo偏移→headingPath辅助定位。依赖：检索交付精排Top5与k=10中间接口、解析/向量化交付五字段、A交付classify/calculate/rewriteProgram、前端适配新事件；假设阈值0.5与300/200截断经三级评测调参；简历措辞维持上轮移交结论。

---
说明：本会话文件策略为只读，未修改任何文件；以上为基于R3评审意见（15条）逐条采纳后的修订稿，接口契约与公共契约（解析JSON/五字段/ES字段/8801三接口/程序schema/分块参数/检索流程/评测指标）保持一致，steps结构四端统一为`[{step,value,unit}]`并已通知模块A对齐。
