# 前端改名与新增展示（修订版）

**评审回应（逐条，R4）**：①[高]改名漏项：采纳。范围扩至全仓品牌文案：前端8处+index.html+package.json(name/description/keywords)+README(标题/简介)+homepage/index.html+application.yml L116提示词"你是派聪明知识助手"→"你是FinSight知识助手"+3个yml库名→finsight_rag（配套迁移由后端执行）；排除docs/、URL邮箱、docker-compose密码、localStorage前缀、Java包名、注释；artifactId变更归后端。验收grep扩至全仓。②[中]watch防御：采纳。与06定序"start必在assistant push之后"，伪代码补空守卫与末尾role校验。③[低]挂载点：采纳。明确插于chat-message.vue消息内容区与Divider之间；双轨顺序：有citations渲染角标并隐藏旧正则，否则旧正则原样。④[高]snippet：采纳。展示snippet=200由06截取下发，LLM上下文buildContext=300不动，删除初稿"改buildContext为200"要求。⑤[高]去重键：采纳。唯一键=chunkId，06按chunkId去重、score降序、上限5；角标数=06长度，前端不自行合并。⑥[高]calc：采纳。steps=[{step,value,unit}]逐步带单位，结果行calcResult+calcUnit；06将process_steps映射为含unit的steps。⑦[高]元数据链路：采纳。本模块给出消费字段清单并依赖01/02交付（见§2末）。⑧[中]/preview：采纳。fileName改可选（fileMd5+pageNo与fileName+token二选一），响应保留content兼容file-preview.vue旧消费者。⑨[中]简历口径：采纳定义（新旧=无rerank混合vs rerank后Top5）但归模块4/B实施，本模块仅消费06精排后citations，不参与对比。⑩[中]高亮词源：采纳。06在citation补hitTerms:string[]，弹层以hitTerms对snippet包含匹配生成<mark>，缺失不高亮。Module B其余问题属B稿职责，本稿不回应。

## 1. 模块职责
本模块负责展示层：①全站品牌文案PaiSmart/派聪明→FinSight（前端8处+index.html+package.json+README+homepage+yml提示词/库名）；②聊天流渲染引用溯源角标（hover高亮命中片段、点击打开原文对应物理页）与计算过程折叠面板；③知识库列表展示解析状态与分块数；④补齐中英i18n。不做检索/解析/计算逻辑：仅消费06经WS下发的结构化citation/calc事件渲染，旧文本"来源#n"正则（chat-message.vue L23-53）作降级双轨。

## 2. 与外部模块的接口
- 06问答（WS）：start帧{"type":"start","msgId"}（必在assistant消息push之后）→chunk/completion/error不变→citation{"type":"citation","msgId","citations":[{chunkId:number,fileMd5,fileName,pageNo,headingPath,blockType,snippet≤200,score,hitTerms?:string[]}]}（chunkId去重、score降序、上限5）→calc{"type":"calc","msgId","result","unit","steps":[{step,value,unit}]}。前端不直连8801、不调/rerank。
- 打开原文：06扩展GET /api/v1/documents/preview：fileMd5+pageNo与fileName+token二选一（fileName改可选），返回{"previewUrl","content"}（content兼容file-preview.vue）；前端window.open(previewUrl#page=N)（物理1基页，与blocks[].pageNo同源），异常降级documents/download。
- 知识库：/documents/uploads行（api.d.ts L136）新增parseStatus(pending|parsing|success|failed)/errorMsg/chunkCount/tableChunks/totalPages，由01/02回写，本模块只读，缺字段显示"-"。
- 元数据依赖（01/02交付）：DocumentVector新增pageNo/headingPath/blockType/tableMarkdown/parentChunkId列；EsDocument/SearchResult补同名字段；ES mapping knowledge_base.json补vector(dense_vector 2048)/pageNo(integer)/headingPath(text+keyword)/blockType(keyword)/tableMarkdown(text)/parentChunkId(keyword)。未交付前前端相关UI降级。

## 3. 实施步骤
步骤1 改名（目标：品牌统一）：zh-cn.ts/en-us.ts system.title→'FinSight'；global-footer版权、page-fun.vue placeholder→$t('system.title')、chat-message.vue标题、input-box.vue placeholder、theme/settings.ts L25水印text:'FinSight'、index.html标题、package.json、README、homepage/index.html、application.yml L116提示词、3个yml库名均改；"已复制/服务器繁忙/连接状态"改$t（script内显式import{$t}from'@/locales'）。以grep锚点定位，不依赖行号。
步骤2 类型与Schema（目标：typecheck可过）：app.d.ts App.I18n.Schema增chat.placeholder/copySuccess/serverBusy/wsStatus/citationTable/citationText/calcTitle/calcResult/calcStep/calcResultUnit/openOriginal、kb.parseStatus.*/chunkCount/parseError；api.d.ts增Chat.Citation（含hitTerms?）与Chat.CalcStep{step,value,unit}，Message增msgId?/citations?/calcSteps?/calcResult?/calcUnit?，UploadTask增五可选字段。input-box.vue watch(wsData)扩展：
```ts
// 定序：06保证start帧在assistant消息push之后，此处仍加守卫防异常
if (data.type === 'start' && data.msgId) { assistant.msgId = data.msgId; return; }
// 按msgId定位消息；找不到或末尾非assistant则放弃，防错挂/空数组报错
const target = data.msgId ? list.value.find(m => m.msgId === data.msgId)
  : (list.value.length && list.value[list.value.length - 1].role === 'assistant'
     ? list.value[list.value.length - 1] : undefined);
if (!target) return;
if (data.type === 'citation') target.citations = data.citations;
if (data.type === 'calc') { target.calcSteps = data.steps; target.calcResult = data.result; target.calcUnit = data.unit; }
```
步骤3 citation-badges.vue（新，挂载于chat-message.vue消息内容区与Divider之间）：props:citations、emit:preview；角标{{c.pageNo}}·{{$t(c.blockType==='table'?'chat.citationTable':'chat.citationText')}}；hover弹NPopover渲染snippet（≤200），以hitTerms包含匹配生成<mark>，缺失不高亮；点击emit('preview',c)；`v-if="msg.citations?.length"`时渲染角标并隐藏旧正则文本，否则旧正则原样（双轨顺序明确）；openOriginal先调preview?fileMd5&pageNo，catch降级handleSourceFileClick。
步骤4 calc-panel.vue（新，角标下方）：NCollapse包NCollapseItem，头部$t('chat.calcResult')：{{calcResult}}{{calcUnit}}；body每步{{$t('chat.calcStep',{n:i+1})}}：{{s.step}} = {{s.value}}{{s.unit}}（逐步单位随step显示）；`v-if="msg.calcSteps?.length"`挂载。
步骤5 知识库解析状态：knowledge-base/index.vue columns（L46-124）增两列：parseStatus渲染NTag（parsing加载态/success绿/failed红+errorMsg的NPopover/pending灰）、chunkCount渲染`row.chunkCount ?? '-'`+tooltip分块构成；render内一律$t。
步骤6 i18n双语：zh-cn.ts/en-us.ts同步全部键并加中文注释，组件一律$t，禁止硬编码。参数配置：无新增前端配置；角标上限5、snippet≤200为06侧常量契约，前端按契约消费。

## 4. 验收点
1. `grep -rn "派聪明\|PaiSmart"`全仓仅剩排除项（docs/、URL邮箱、密码、localStorage前缀、Java包名、注释）；pnpm typecheck && pnpm build通过。
2. 问答结束角标数=06 citations长度且≤5；hover弹层含hitTerms命中的<mark>；"打开原文"按fileMd5+pageNo定位物理页，失败自动降级下载。
3. calc事件到达→面板显示结果+整体单位+每步逐步单位；无calc事件无残留占位。
4. 知识库pending→parsing→success/failed流转与分块数正确；接口缺字段显示"-"不报错。
5. 中英切换后全部新增文案随locale变化，全仓无新增硬编码。
6. start帧乱序/缺失时控制台无异常、不挂错消息（守卫生效）。

## 5. 风险与假设
- 依赖06：start/citation/calc三事件、/preview fileName可选化、hitTerms、chunkId去重；未就绪时角标/面板自动隐藏，旧正则双轨为降级方案。
- 元数据链路依赖01/02新增DocumentVector列与ES mapping字段；未交付前相关UI降级（无pageNo显示"-"），主流程不受阻。
- WS单帧体积：snippet≤200、citations≤5，弹层仅摘要不整表渲染；库名改动需后端配套迁移脚本，本模块仅列清单。
- msgId竞态残余：start帧丢失时回退"最近一条assistant"可能挂错消息，属已知限制。
- VITE_STORAGE_PREFIX保留PaiSmart_，属内部细节，不影响品牌验收。
