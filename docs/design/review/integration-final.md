## 全局问题清单（按严重度排序）

1.【高】线格式字段名互斥：模块A终稿锁定Schema字段`blockType`（A侧R1"B改@JsonProperty(blockType)"）；模块B终稿线格式为`type`（B侧R1"@JsonProperty(type)"）。双方R1均宣称"契约单源已解决"，结论却相反；仅线上名未定，DB/ES列均为blockType。须以parse_result.schema.json单源定稿（建议blockType，避免与程序schema的"type"混淆）并补双向契约测试。
2.【高】steps结构未收敛：模块5仍为`[{step,value}]`（单位内嵌步文本），模块6/7/8已统一`[{step,value,unit}]`，模块6声称"已通知A修订#12"但模块5文本未改；/calc响应process_steps同此，模块8按含unit消费。模块5终稿必须改四端一致。
3.【高】指代重写时序自相矛盾：模块6步骤1分类词典不含"营业总收入/多少"，验收⑥用例"它的营业总收入是多少"首轮即分QA，步骤6重写（calc分支内）永不触发；且模块5 A4"重写→分类一次"与模块6"分类一次→重写不改分类"顺序相反。须统一为"触发（指代词+有calc历史）→重写→分类一次"。
4.【中】connect-timeout互斥：A=5s（称"统一5s"）、B=10000（称"统一10s、A同源复制"）。
5.【中】hitTerms链路缺环：模块7/8要求SearchResult→citations携带hitTerms做`<mark>`高亮，模块4/6正文均未定义该字段。
6.【中】start帧缺归属：模块7依赖06下发{"type":"start","msgId"}且定序"assistant push之后"，模块6 WS协议无start事件。
7.【中】/api/v1/eval/ingest无实现归属：模块8指定"模块2/3交付"，模块2/3设计稿均无该端点。
8.【中】rerank开关缺失：模块8要求searchWithPermission带rerank开关跑新旧两路，模块4声明"签名不变"且步骤无开关路径。
9.【中】/preview与/page端点不一致（模块7=GET /api/v1/documents/preview fileName可选；模块8=新增/page端点）。
10.【中】bbox溯源断链：模块B落库bbox_x0~y1/scanned/ocrConfidence，模块3/7/8的ES mapping与SearchResult均无bbox，"报表位置"溯源端到端不通。
11.【中】库名finsight_rag迁移无归属：模块7仅列清单"后端执行"，无后端模块认领。
12.【低】calc历史条目缺program字段（模块6需、模块5跨14清单无）；tableName推导归属分歧（5跨11归检索、6步骤2自推导）；MAX_SNIPPET_LEN=300与snippet≤200命名冲突（上下文300/展示200语义已一致）；test-eval userId与模块3"userId=数字ID字符串"口径冲突；简历口径A6/4跨低2/5跨17/6低5/7⑨多次"移交文档负责人"未定稿；设计稿未落盘docs/design/。

## 收敛判断

NEED_ROUND3: yes——存在3项高严重度跨模块契约互斥（线字段名、steps结构、指代时序），且M4前置依赖（ingest端点、rerank开关）与M3库名迁移无归属。

## 集成要点

- 契约单源：schema.json定稿线字段名（建议blockType）、connect-timeout=5s、steps四端统一[{step,value,unit}]，A/B同源复制+双向契约测试。
- WS定序：start(assistant push后)→status→chunk/citation(含hitTerms、snippet≤200、chunkId去重≤5)→calc→completion{status:"finished"}/error{message,error}；calculable=false不发calc改发QA降级（前缀"无法确定性计算:"）。
- 指代：触发=含指代词且有calc历史，重写先于分类、分类恒一次，失败降级QA；rewriteProgram复用complete()。
- 检索：签名不变，增(k,rerank开关)重载供评测新旧路；recallK=topK*30、minScore=0.3、isPublic+userId双值权限、8801(qwen3-reranker,3s)→DashScope gte-rerank→规则分。
- ES：id=fileMd5:chunkId覆盖写、chunkId=keyword、_meta.version=2蓝绿v1/v2+IndexRouter窗口降级；DocumentVector核心5字段为准，bbox等B侧扩展仅MySQL。
- 评测：M4前置=ingest端点、rerank开关、prompt无"派聪明"；test-eval隔离+事后清理；解析直调8801不落库。
- 打开原文统一GET /api/v1/documents/preview?fileMd5&pageNo（保留fileName+token旧路径）。
- 里程碑：M1=A步骤1-6+B Step0-6+向量化（ES随M1流水线验收）；M2=检索4+计算5+问答6；M3=改名7（库名迁移并入M1/M2后端）；M4=评测8。需求覆盖已闭环：34份全流程、中英文、计算不落LLM、改名、docs（含设计稿落盘待办）、三级评测。
- 简历定稿：文档负责人一次收敛——栈=pdfplumber/Camelot/PaddleOCR、Tika仅过渡兜底、计算结构化WS下发且LLM仅产程序。
