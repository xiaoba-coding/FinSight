核对仓库现状（ElasticsearchService.java L40/L78 硬编码索引、EsDocument 9字段/9参构造器、knowledge_base.json 中 chunkId=integer、VectorizationService 用 UUID 随机 id、application.yml 已有 `elasticsearch:`/`embedding:` 前缀）后，以下为修订后的完整设计稿全文。

# 向量化与ES索引改造（R3修订稿）

## 0. 评审逐条回应（A与跨模块项全部采纳；B专属项移交B模块，A仅同步字段约定）
- A高1回填时序【采纳】：启动仅触发@Async异步重建，回填完成→快照校验→通过才原子切换；校验失败不切换、旧别名持续服务、补偿后重跑，启动不阻塞。
- A高2【采纳】：新增步骤5改造ElasticsearchService，bulkIndex/deleteByFileMd5加target重载，旧单参方法保留标@Deprecated。
- A中3幂等【采纳】：EsDocument.id改"fileMd5:chunkId"确定性覆盖写，deleteByQuery加waitFor刷新，验收2瞬时成立。
- A中4 chunkId【采纳】：mapping显式改chunkId=keyword（MySQL仍Integer），与契约#3一致。
- A中5 consumerPause【采纳】：取消暂停机制，写入始终走IndexRouter.current()，切换后别名指向同一物理索引，Consumer全程不停（不连累解析）。
- A中6【采纳】：新增EsAdminController（POST /api/es/reindex，限ADMIN）触发EsReindexTask；IndexRouter列入步骤1。
- A低7【采纳】：三个新类补类级Javadoc（见步骤3/4示例）；索引配置并入现有elasticsearch.index.*前缀，不新增es.index.*。
- 跨高1窗口期降级【采纳】：与B约定IndexRouter.isRebuilding()=true时仅textContent+isPublic检索、跳过规则加分与精排。
- 跨中2回滚载体【采纳】：物理索引改knowledge_base_v1/v2蓝绿，切换后v1保留一个对账周期再删。
- 跨低3 userId【采纳】：EsDocument.userId=数字用户ID字符串，由Consumer/文档服务统一转换，与B term过滤口径一致。
- 跨低4简历【采纳】：PDFBox口径由文档组修订为pdfplumber/Camelot/PaddleOCR；本模块边界（禁Python重写分块、评测经Java触发）不变。
- B专属项【移交B模块】：并集双分null处理、DashScope模型名、ChatHandler归属；A不新增period字段（契约#3未含），跨期判定由B按headingPath/文件名正则提取年份。

## 1. 模块职责
将M1落库的正文/表格语义块（含5新字段）经EmbeddingClient生成2048维向量写入ES，支撑KNN+BM25双路检索与权限过滤；唯一负责mapping（v2）与蓝绿升级（建v2→异步回填→快照校验→原子切换→对账→延迟删旧）。不做分块生成（M1）、不做排序重排（B）。

## 2. 与外部模块的接口
- 输入：M1写入document_vectors的分块（含blockType/headingPath/pageNo/tableMarkdown/parentChunkId）；触发不变，FileProcessingConsumer调vectorize(fileMd5,userId,orgTag,isPublic)；EsReindexTask/EsReconcileTask内部触发。
- 输出：EsDocument→elasticsearchService.bulkIndex(docs,target)，target=IndexRouter.current()（重建态=v2、正常=别名）；重传先deleteByFileMd5(fileMd5,target,true)。
- 嵌入文本：table块取tableMarkdown语义化"表名|列头:值"，其余取textContent；分批由EmbeddingClient内置（batch-size=10）；超长按embedding.max-chars截断并告警。
- 与B契约：B经IndexRouter.isRebuilding()判定降级；本模块保证(fileMd5,chunkId)可聚合，供B去重与Recall@10中间结果；userId=数字ID字符串供B term过滤。

## 3. 实施步骤
步骤1 实体与路由：model/DocumentVector.java加5字段（parentChunkId Integer可空，与chunkId同型）；entity/EsDocument.java加同5字段、新增14参构造器、保留9参旧构造器、vector注释改"2048维"；新增service/IndexRouter.java。
```java
/** 索引路由：重建态写v2物理索引，正常态写别名；注入VectorizationService，B查询经isRebuilding()降级 */
public class IndexRouter {
    public String current() { return rebuilding ? "knowledge_base_v2" : "knowledge_base"; }
    public boolean isRebuilding() { return rebuilding; }
}
```
步骤2 mapping v2与重建：resources/es-mappings/knowledge_base.json、config/EsIndexInitializer.java、新增service/EsReindexTask.java、service/EsReconcileTask.java。mapping加5字段+isPublic，chunkId改keyword，vector保持dense_vector 2048/cosine/index:true，_meta.version=2。
```java
/** 索引重建执行器：回填/校验/切换，Redis锁选leader，仅leader执行 */
@Async void rebuild() {
    if (!redisLock.tryLock("es-rebuild")) return;    // 多实例仅leader重建
    createIndexIfAbsent("knowledge_base_v2");        // 旧v1不动，作回滚载体
    snapshot.forEach(md5 -> backfill(md5));          // 失败重试3次入补偿队列
    if (!verifySnapshot(snapshot)) return;           // 校验失败不切换，补偿后重跑
    updateAliases(removeAlias(v1), addAlias(v2));    // 原子一步切换，窗口<1s
    esReconcileTask.scheduleNow();                   // 对账补齐后延迟删v1
}
```
步骤3 改造VectorizationService：service/VectorizationService.java，public签名不变（Consumer无感）。
```java
public void vectorize(String fileMd5, String userId, String orgTag, boolean isPublic) {
    String target = indexRouter.current();           // 重建窗口期=v2，正常=别名
    elasticsearchService.deleteByFileMd5(fileMd5, target, true); // 幂等清理并刷新
    List<DocumentVector> valid = validateChunks(repository.findByFileMd5(fileMd5));
    // id=fileMd5:chunkId确定性覆盖写；分批嵌入由EmbeddingClient内置(batch-size=10)
    bulkIndex(toEsDocuments(valid, embeddingClient.embed(buildTexts(valid)), target));
}
/** 表格块语义化"表名|列头:值"，超maxChars截断尾部行并告警
 *  @param v 分块  @return 嵌入文本 */
private String buildEmbeddingText(DocumentVector v) { /* table→tableMarkdown，其余→textContent */ }
/** 过滤无效块：table缺tableMarkdown拒绝并告警，其余缺失仅WARN
 *  @param chunks 分块列表  @return 可索引块列表 */
private List<DocumentVector> validateChunks(List<DocumentVector> chunks) { /* 按上述规则 */ }
```
步骤4 对账：EsReconcileTask @Scheduled（elasticsearch.index.reconcile-cron，默认10分钟），MySQL fileMd5集合 vs ES terms聚合，缺失重放vectorize；切换后v1保留一个周期再物理删除。
步骤5 ElasticsearchService与控制器：ElasticsearchService.java加bulkIndex(docs,target)、deleteByFileMd5(md5,target,waitFor)重载（旧单参方法@Deprecated保留，默认走别名）；新增controller/EsAdminController.java，POST /api/es/reindex限hasRole('ADMIN')，触发esReindexTask.rebuild()。
步骤6 配置（并入现有前缀，不再新增es.index.*）：
```yaml
elasticsearch:
  index:
    alias: knowledge_base        # 活动别名，启动探测
    mapping-version: 2           # 不符自动触发重建
    auto-rebuild: true
    reconcile-cron: "0 */10 * * * ?"
embedding:
  max-chars: 12000               # 超长截断阈值(≈8K token，中文保守估算)
```

## 4. 验收点
1) mapping含5新字段+isPublic、chunkId=keyword、vector dims=2048、_meta.version=2。
2) M1重解析后34份半年报：ES docCount==MySQL块数；同fileMd5重跑无重复。
3) 抽样table块tableMarkdown非空、textContent为语义化文本、parentChunkId指向父块、headingPath完整。
4) 重建演练：删v2重启不阻塞，异步回填→校验→原子切换→对账后删v1；期间旧索引可查、B降级生效、写入无丢失。
5) KNN冒烟命中、向量非全零、modelVersion==text-embedding-v4。
6) 对账演练：删一条ES文档10分钟内自动补偿；/api/es/reindex非admin返回403。
7) 单测：14/9参构造器、buildEmbeddingText分支、超长截断告警、回填幂等、快照校验失败不切换。

## 5. 风险与假设
- 依赖M1先行重解析存量34份；延期则仅新文件向量化并告警，验收2口径收窄。
- text-embedding-v4有token上限：截断丢尾部行并告警；表格整体超限按行拆子块（与M1约定）。
- 回填异步数分钟：期间旧索引可读、写入始终走router无丢失；多实例Redis锁防并发；auto-rebuild=false仅告警并暂停向量化。
- ik分词对markdown竖线有噪音：语义化文本供检索，tableMarkdown仅存档展示。
- ES 8.10 dense_vector须index:true且dims固定；模型维度变更须重建并升mapping-version。

---

说明：本会话文件策略为只读且无法提升权限，故未将稿件写入 docs/，以上即交付全文（纯文本Markdown，约2100字）。如需落盘，请由主代理写入 `docs/design/向量化与ES索引改造_R3.md`。
