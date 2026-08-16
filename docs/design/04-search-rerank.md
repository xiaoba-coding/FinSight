已对照仓库现状核对关键事实（`HybridSearchService`（KNN+rescore、`field("public")`过滤、`textOnlySearchWithPermission` minScore=0.3）、`SearchResult`/`EsDocument` 字段、`knowledge_base.json`（权限字段实为 `isPublic`）、`ChatHandler`（现仅 `searchWithPermission(msg,userId,5)` 无阈值/rerank）、`VectorizationService`/`FileProcessingConsumer`（EsDocument.userId 取自 `task.getUserId()`）），评审意见所述缺陷（public 分支恒0命中、userId 口径、headingPath term 恒不中、minScore 漂移、ChatHandler 归属缺失等）均属实。以下为修订稿全文。

---

# 双路检索与重排（R4修订版）

## 0. 逐条回应（R2评审）
- B-高1 采纳：mergeUnion 对单路命中缺失的另一路分补 0；FinanceRerankRule 归一化前判空补 0；验收改为"任一路命中不因缺失分抛异常"。
- B-中1 采纳：headingPath 由 term 改 match_phrase 命中表头/路径；BM25 路显式 minScore=0.3d 与现 textOnlySearchWithPermission 对齐。
- B-中2 采纳：DashScope 降级模型名统一 gte-rerank，8801 内置 qwen3-reranker 不变，配置新增 dashscope.model。
- B-中3 采纳：ChatHandler 的 0.5 阈值过滤与不再调 /rerank 归属问答模块实施（现码本就无该逻辑）；本模块交付 rerankScore∈[0,1] 契约并在接口节明示，双方不重复调用。
- B-低1 采纳：跨期+3 依据 headingPath 正则提取年份（20\d{2}）集合≥2 判定，不新增字段；minScore 已声明。
- 跨-高 采纳：约定窗口期降级——别名版本/字段未就绪时仅 textContent+isPublic 检索，跳过规则加分与精排，新字段置空。
- 跨-中 采纳：旧索引保留一个对账周期后由模块A删除，本模块只读别名、不感知回滚。
- 跨-低1 采纳：权限 should 同时匹配 userId 原值与 userDbId（两值取或），并修复 public→isPublic 恒0命中。
- 跨-低2 部分采纳：简历口径属全局文档由评审收敛；本模块边界明确——解析/OCR 在 Python 微服务，Java 侧仅消费其 JSON，不重复实现。

## 1. 模块职责
将 HybridSearchService 改造为真双路：KNN 与 BM25 独立召回 topK*30 取并集，经财务规则粗排、Qwen3-Reranker 精排，输出带双路分与元数据（fileMd5/chunkId/blockType/pageNo/headingPath/tableMarkdown/parentChunkId）的 TopN（生产5/评测10），全程权限过滤。不做：向量生成、入库、问答生成、二次精排。

## 2. 与外部模块的接口
- 输入：searchWithPermission(query,userId,topK) 签名不变，内部 recallK=topK*30；评测以 topK=10 走同一生产链路。
- Python 微服务：本模块交付 POST :8801/rerank（rerank_service.py；请求 {"query","docs":[{"index","text"}]}，响应 [{index,score}] 0-1），解析模块仅统一挂载。
- 输出：SearchResult 新增上述元数据字段及 knnScore/bm25Score/rerankScore(Double)、parentChunkId(Integer)，供问答模块拼证据、页码引用与计算 tables。
- 索引：只读别名 knowledge_base（v2+_meta.version=2 协议）；mapping owner=向量化模块；权限字段按 mapping 实名 isPublic（修复现码 field("public") 恒0命中）。
- ChatHandler 契约：问答模块负责 0.5 阈值过滤且不再调 /rerank（新增逻辑归属问答模块）。

## 3. 实施步骤
**步骤1 实体扩展**：entity/SearchResult.java（本模块 owner）新增元数据与双路分字段（chunkId 维持 Integer）；EsDocument 归模块A不改。
**步骤2 真双路改造**（service/HybridSearchService.java）：权限过滤抽为 private Query buildPermissionFilter(String userDbId, String userIdRaw, List<String> tags)：bool.should(isPublic=true | userId∈{userDbId,userIdRaw} | orgTag∈tags).minimumShouldMatch(1)。核心：
```java
// 路1 KNN：仅向量+权限filter，显式size；vec来自EmbeddingClient
var knn = esClient.search(s -> s.index(ALIAS).knn(kn -> kn.field("vector")
    .queryVector(vec).k(recallK).numCandidates(recallK)
    .filter(f -> f.bool(b -> b.filter(permFilter)))).size(recallK), EsDocument.class);
// 路2 BM25：match(textContent,And)+minScore(0.3)+权限filter，去掉rescore
var bm25 = esClient.search(s -> s.index(ALIAS).query(q -> q.bool(b -> b
    .must(m -> m.match(t -> t.field("textContent").query(query).operator(Operator.And)))
    .filter(permFilter))).minScore(0.3d).size(recallK), EsDocument.class);
```
mergeUnion 按 fileMd5:chunkId 去重、单路缺失分补0；embed 失败仅走 BM25；search() 匿名分支改调同一核心 doSearch()。
**步骤3 FinanceRerankRule**（新类 service/FinanceRerankRule.java，@Service）：类级 Javadoc（职责+调用方），方法 public List<SearchResult> rerank(List<SearchResult> results, String query)（Javadoc 注明参数/返回）。双路分各自 min-max 归一化（null 先补0、max==min 取0.5）后 0.5:0.5 加权；规则分：①tableMarkdown 数据行≥2→+5；②指标词 match_phrase 命中 headingPath 或表头→+5；③headingPath 提取年份集合≥2→+3；④blockType 权重 table×1.2>paragraph×1.0。
**步骤4 RerankService**（新类 service/RerankService.java，@Service）：public List<SearchResult> rerank(String query, List<SearchResult> candidates, int topK)（Javadoc 注明参数/返回/异常）；候选池=规则分前 poolSize=max(topK,20)；降级链：8801（qwen3-reranker，3s 超时）→DashScope gte-rerank（适配 results[{index,relevance_score}]）→规则分倒序；失败仅告警不抛异常；分写回 rerankScore 取 topK。同时交付 rerank_service.py（模块/函数 docstring+关键步骤注释）。
**步骤5 配置**（application.yml，带注释）：
```yaml
finsight:
  rerank:
    base-url: http://localhost:8801  # Python微服务(本模块实现/rerank,解析模块挂载)
    timeout-ms: 3000                 # 超时即降级
    pool-size: 20                    # 精排候选池下限
    model: qwen3-reranker            # 8801内置模型
    dashscope:
      model: gte-rerank              # 云降级模型名,与DashScope公开模型一致
      api-key: ""                    # 空则跳过云降级
```

## 4. 验收点
- 双路独立：两请求均 .size(recallK)、KNN 无 must 关键词；union 去重后条数>任一路；缺失分按0归一化不抛异常；search() 与 searchWithPermission 行为一致。
- 权限与字段：isPublic 修复后公开文档可命中；userId 原值与 userDbId 任一命中自己文档；跨 orgTag 不出现；TopN 含全部新字段。
- 规则可测：+5/+5/+3 与 table 权重生效（match_phrase 实测命中）；BM25 minScore=0.3 生效；pool-size=max(topK,20) 成立。
- 降级链：8801 在线按 0-1 分排序；kill 后走 DashScope gte-rerank 或规则兜底且不抛异常；窗口期别名未就绪仅 textContent+isPublic 检索。
- 评测：topK=10 经生产链路跑通 Recall@5/10、MRR、NDCG@k（前置 M1 存量重解析，docCount 校验仅统计含新字段块），报告落 docs/eval/。

## 5. 风险与假设
- 风险：并集候选池延迟→pool-size+3s 超时兜底；8801 未部署→DashScope gte-rerank→规则分两级降级；窗口期旧索引无新字段→规则分跳过、新字段置空（问答模块感知降级）；存量脏数据依赖 M1 重解析与对账；userId 两值取或仍有存量口径差异→由模块A统一写入规范。
- 假设：指标词表覆盖年报常见科目，冷门科目由 KNN 语义路兜底；rerank 推理在 Python 侧，Java 不引入本地推理依赖；parentChunkId 全链 Integer；旧索引保留一个对账周期后由模块A删除，B 只读别名不感知。

---

**说明**：本任务为纯文本设计稿交付，无需写文件，故未产生文件改动；如需落盘可指定 docs/ 下路径由主代理写入。修订要点：缺失分补0、headingPath 改 match_phrase、minScore 对齐 0.3、DashScope 模型名 gte-rerank、ChatHandler 归属问答模块、窗口期降级、userId 双值取或、旧索引保留对账周期，均已在正文落实并可在 §4 逐项验证。
