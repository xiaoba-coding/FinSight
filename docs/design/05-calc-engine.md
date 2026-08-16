# 财务计算引擎（R3修订稿）

## 逐条回应评审意见
【A1·表内单位】采纳。lookup返回(value,unit)，表头"单位：万元/亿元"解析表单位随步传播；add/sub须同单位、div同单位得"倍"、换算须显式unit_convert；对外顶层unit+步文本内嵌单位，process_steps保持契约{step,value}。
【A2·Python服务定位】采纳。8801为单FastAPI：/parse归M1（本稿不重复）、/calc归本模块、/rerank归M4；Java Tika链路为过渡兜底不动；验收=健康检查+/calc契约测试。
【A3·表名归一】采纳。normalize_table=去空白→精确→同义词（利润表/合并利润表…）→前缀唯一匹配；多候选歧义→calculable=false；validator与lookup共用Python同一归一单点。
【A4·多轮消解】采纳。calc单轮确定性；指代由ChatHandler取Redis最近type=calc条目的program重写为完整问句再分类，复用complete()；时序"重写（可多次）→分类（仅一次）"，分类次数恒为1；无历史或重写失败→QA。
【A5·双份校验】采纳。Python为权威（ref/lit越界、除零、单位一致性仅Python校验）；Java仅结构预检；失败message由Python透传。
【A6·注释规范】采纳。伪代码改标准Javadoc（@param/@return）+中文行注释，见步骤1-3示例。
【跨7·CalcIntent】采纳。enum CalcIntent{CALC,QA}为纯枚举（不带方法），唯一定义于service/calc包；公式/表/单位存CalcIntentDetail注册表（启动时由ai.calc.intent-rules装载的内存Spring Bean，重启重载），不占枚举。
【跨8·CalcFacade】采纳。删门面；统一CalcService.calculate(CalcRequest{question,evidences})，tables由ChatHandler从evidences构建。
【跨9·CalcResult】采纳。五字段{value,unit,processSteps,calculable,message}；B以isCalculable()判降级。
【跨10+R3高·分类入口】采纳。唯一实现类CalcIntentClassifier、唯一入口CalcService.classify(String)（薄委托）；ChatHandler单点调用；步骤4 calculate内删classify，消除三处签名矛盾；通知B统一调用CalcService.classify。
【跨11·证据→表名】采纳。EvidenceDTO补tableName/fileMd5（不改契约1/2，检索模块按headingPath末级标题去序号推导）；同(fileMd5,tableName)多chunk按pageNo升序+行序拼接、去重表头行重建完整表格（不取最高分单块），无tableMarkdown以text按行拼接兜底。
【跨12·steps单位】采纳收敛。Python响应/CalcResult/WS事件/前端四端统一：steps=[{step,value}]，单位仅顶层unit+步文本内嵌（如"营业总收入 4,110.5万元"）；引擎内部仍逐步校验单位。
【跨13·重试】采纳。传输类失败（连接/超时/5xx）重试1次（finsight.python-parse.retry语义=传输重试）；语义失败（200但message非空，如除零）不重试；NL2Program解析/预检失败重试1次再转QA；判定收敛CalcService单点。
【跨14·历史schema】采纳。Redis条目改Map<String,Object>（Jackson序列化）：calc条目{type:"calc",role,content(展示文本),result,unit,steps,timestamp}；get/updateConversationHistory按Object读写并兼容旧String条目；LLM组装仅取role/content。
【跨15·包路径】采纳。全落service/calc/，按实际路径service/ChatHandler.java引用。
【跨16·rerankScore】采纳。SearchResult新字段清单归检索模块稿，本模块仅经EvidenceDTO消费。
【跨17·简历】采纳。技术栈行改pdfplumber+Camelot+PaddleOCR；"计算结果结构化直接WS下发、LLM仅产程序"；Tika=过渡兜底、正式栈=8801 /parse，并存口径交文档负责人核对。
【跨18·中英文】采纳。NL2Program system含中英few-shot各1-2条；行名/表名/period同义词分中英；unit_convert支持万元/ten thousand；英文FinQA同链路。
【跨19·配置键】采纳。8801复用finsight.python-parse.{base-url,connect-timeout,read-timeout,retry,max-concurrency}；自有键ai.calc.{intent-rules,few-shot}。
【跨20·其他】采纳。bbox按pt左上原点消费；Recall@10、/rerank归M4；评测走生产链路，FinQA仅离线转程序标注不改分块。
【R3中·步骤2】采纳。补CalcProgramValidator.validate(String json)→List<Map<String,Object>>（可解析/op白名单/ref<当前索引/period非空），签名与伪代码见步骤2；重试与转QA落CalcService。
【R3中·FinQA op覆盖】采纳。映射：multiply/divide/add/subtract→mul/div/add/sub；scale→mul(lit倍数)；negate→mul(lit-1)；change_ratio→sub(div(a,b),lit 1)；greater/less→compare；exp/log/power/sqrt/count不可映射→样本标"op不可映射"不入EM分母，报告附可映射率；验收改"可映射样本EM≥80%且可映射率≥90%"。
【R3中·period归一】采纳。去"年/年度/财年/FY"前缀取纯数字；"YYYY-MM-DD"取年份；"最近/current/latest"→表内最大年份；中英同义词表。
【R3低·Adapter/重试键/注册表】采纳。FinqaProgramAdapter移src/test/java/…（离线转换工具）；重试键语义见跨13；CalcIntentDetail=内存Bean，生命周期=应用运行期。
【B接口相关】①本模块只定义calc事件{type:"calc",msgId,result,unit,steps}；completion缺status:"finished"、error缺error字段属B前端契约，请B保留并列入验收；②多轮指代见A4（复用complete()）；③历史schema见跨14；④表格豁免300字符截断（按表格边界截断）属B，本模块要求tableMarkdown完整入表；⑤降级文案=固定前缀"无法确定性计算："+message透传（采纳，闭环可解释性）；⑥calc分支不发chunk，耗时数秒需"计算中"态与降级时序，属B前端验收；⑦旧refStart/refEnd等配置处置归B，本模块不涉及。

## 1. 模块职责
实现"确定性计算不让LLM直接算"：数值问题经规则分类→NL2Program生成受限JSON程序→Python引擎（8801 /calc）白名单解释器（pandas+Decimal，sympy辅助）确定性执行，返回数值、逐步过程与单位。不做检索/文本生成/PDF解析（仅消费EvidenceDTO）；非数值问题返回QA交ChatHandler走普通RAG。

## 2. 与外部模块的接口
输入：ChatHandler经searchWithPermission取top5（权限过滤保持）→由evidences构建tables→CalcService.calculate(CalcRequest{question,evidences})；输出CalcResult{value,unit,processSteps,calculable,message}。EvidenceDTO{chunkId,fileMd5,blockType,tableMarkdown,headingPath,pageNo,tableName,score}由检索模块填充。下行POST {finsight.python-parse.base-url}/calc，请求{program,tables:{表名:Markdown}}，响应{result,process_steps:[{step,value}],unit,message}；WebClient复用DeepSeekClient风格，超时/重试取统一键。程序schema：[{"op":"lookup","table":"利润表","row":"营业总收入","period":"2023"},{"op":"div","a":{"ref":0},"b":{"lit":2}}]，a/b为{"ref":n}（0基，n<当前索引）或{"lit":x}；ops白名单lookup/div/mul/add/sub/compare(gt,lt,eq)/agg(sum,avg,min,max)/unit_convert。DeepSeekClient新增complete(String system,String user)→String（stream:false，取choices[0].message.content），三模块共用。

## 3. 实施步骤
**步骤1 规则分类**：新建src/main/java/com/yizhaoqi/smartpai/service/calc/CalcIntentClassifier.java；classify(String)→CalcIntent；词典ai.calc.intent-rules（毛利率/ROE/资产负债率/同比增长等），命中装载CalcIntentDetail。
```java
/**
 * 规则分类：命中指标词典返回CALC，否则QA（纯规则，不调LLM）
 * @param question 完整问句（含多轮重写后）
 * @return 二元分类结果，供ChatHandler分支
 */
public CalcIntent classify(String question) {
    return keyword.match(question) ? CalcIntent.CALC : CalcIntent.QA; // 命中登记CalcIntentDetail
}
```
**步骤2 NL2Program与预检**：新建service/calc/NL2ProgramGenerator.java（调complete()，system含中英few-shot，要求仅输出JSON数组）、CalcProgramValidator.java。
```java
/**
 * 结构预检：仅验JSON可解析/op白名单/ref<当前索引/period非空，数值校验归Python
 * @param json LLM输出程序串
 * @return 合法返回程序List，非法返回null（由CalcService重试1次后转QA）
 */
public List<Map<String,Object>> validate(String json) { ... }
```
**步骤3 Python /calc执行引擎（权威）**：新建python/parse-service/app/calc_engine.py（模块docstring+函数docstring+中文关键步骤注释），main.py挂/calc。pandas重建DataFrame；表头"单位：万元"解析表单位随lookup传播；表名/行名/period归一（中英同义词）；add/sub同单位、div同单位得"倍"；Decimal全程计算防浮点误差；白名单解释器直接构造Decimal运算（无eval，NodeVisitor仅放行dict/list/str/数值/布尔）；unit_convert白名单（元/万元/亿元/%/倍）。
```python
def lookup(tables, op):
    """按报表/行名/期间取数：表名归一+行名同义匹配，返回(value, unit)"""
    df = tables[normalize_table(op["table"])]  # pandas重建，表头单位已解析
    unit = df.attrs.get("unit", "元")          # 表头“单位：万元/亿元”等
    row = match_row(df.index, op["row"])       # 行名同义词容错
    return Decimal(str(df.loc[row, norm_period(op["period"])])), unit
```
**步骤4 CalcService集成**：新建service/calc/CalcService.java（类级Javadoc职责+调用方，方法Javadoc含@param/@return）：calculate(CalcRequest)依次complete→预检→调/calc→组装CalcResult（不分类，分类已由ChatHandler经CalcService.classify完成）；evidences空或Python message非空→calculable=false并透传；传输失败重试1次。修改service/ChatHandler.java：CALC走本链路并WS下发{type:"calc",msgId,result,unit,steps}，失败降级QA注明"无法确定性计算："+message；历史按跨14写入。配置：AiProperties扩展ai.calc.{intent-rules,few-shot}与finsight.python-parse.*。
**步骤5 FinQA适配**：src/test/java/…/FinqaProgramAdapter将嵌套标注按映射表转统一op序列，驱动8801 /calc比对gold，输出程序执行准确率与可映射率；仅离线转换，不改分块/向量化。

## 4. 验收点
①dev.txt抽样100题分类准确率≥90%，指代追问可算或明确降级；②NL2Program JSON可解析率100%、预检通过率≥95%（重试1次口径）；③FinQA可映射样本EM≥80%且可映射率≥90%（英文同链路）；④10家公司三大表10类指标与人工核算一致，万元/亿元表头换算正确；⑤除零、单位混算、表名歧义、evidences空均返回可解释失败（calculable=false+message）；⑥微服务宕机/超时→重试1次后降级QA；⑦8801契约测试（样例program→期望result）通过；⑧依赖tableMarkdown/tableName未就绪不验收（硬依赖M1）。

## 5. 风险与假设
- LLM输出JSON不稳定：few-shot+重试1次+宁缺毋错降级。
- 依赖M1的tableMarkdown质量与契约2/3字段落库：行名模糊匹配+同义词表兜底，行缺失→calculable=false附过程说明。
- 表头单位缺失或表述多样：单位词典兜底"元"并展示，跨表错配由单位一致性校验拦截。
- 安全：白名单解释器+NodeVisitor，无eval/exec/动态属性访问；服务内网部署，鉴权沿用现有体系。
- 多轮指代依赖Redis历史program：无历史时降级QA，不建跨轮状态机，避免状态漂移。
- FinQA不可映射op不入EM分母，以可映射率单列，避免指标虚高。

（本稿为纯文本设计输出；本会话文件策略为只读，如需落盘docs/design/请由主代理写入。）
