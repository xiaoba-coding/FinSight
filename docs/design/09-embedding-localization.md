# FinSight RAG 本地化 Embedding 工程架构方案

## 1. 背景与总体决策

现状：Embedding 依赖 DashScope text-embedding-v4 闭源 API（单请求上限 10 条、免费 RPM 硬限），27 万 chunk 全量入库实测被 429 退避拖垮；ES mapping dims=2048，`VectorizationService` 硬编码模型名 `text-embedding-v4`，无本地推理能力，无缓存复用。

**总体决策一句话**：本地部署 **TEI + bge-m3（FP16，1024 维）** 作为主方案，**Qwen3-Embedding-4B（MRL 截 2048）** 作为免重建回退路径；链路为 Kafka 文件级异步任务 + Guava 令牌桶限速 + Redis 文本级向量缓存 + ES 蓝绿索引切换；检索质量以评测门禁把关，任一环节失败可配置级回退 DashScope。

## 2. 总体架构（分层与数据流）

```
解析完成 → FileProcessingConsumer
  → VectorizeTaskProducer → Kafka vectorize topic（文件级元数据）
  → VectorizationConsumer（并发 4~8）
      → ChunkPageLoader（MySQL 分页拉 chunk）
      → EmbeddingVectorCache.get（Redis 文本哈希，miss 置 null）
      → TokenBucketRateLimiter.acquire（rate = 实测×0.8）
      → EmbeddingClient.embed(batch 128) → TEI(8802) /v1/embeddings
      → 合并保序 → cache.put（float32 + TTL）
      → ES bulk(300/批) → 新物理索引（别名蓝绿切换）
  → 失败批次置 null 记 skipped → 重试 3 次 → DLT
  → VectorizeLagMonitor（lag 告警，软背压）
```

- **推理层**：TEI 容器（`ghcr.io/huggingface/text-embeddings-inference:cuda-1.6`，端口 8802，8801 保持 Python 服务承载 rerank/eval），连续批处理 + 动态 padding，原生 OpenAI 兼容 `/v1/embeddings`，响应解析复用现有逻辑。
- **模型层**：bge-m3（568M、1024 维、8192 token、MIT，FP16 显存约 1.1GB）；升级路径 Qwen3-Embedding-4B（4096 维，MRL 可截 2048）。
- **平台层**：Kafka 文件级任务队列（复用既有 topic 机制与 DLT 死信）、Guava 单机令牌桶、lag 监控告警软背压（pause 为人工确认的第二级手段）。
- **缓存层**：Redis String，`emb:{modelVersion}:{md5(embeddingText)}` → float32 字节数组；文本级（非文件级）缓存以跨文件复用 boilerplate/GT 文本；与 `deleteByFileMd5` 文档级幂等正交，删文档不清缓存，仅模型升级清版本键。
- **治理层**：GT 子集 A/B 评测门禁、蓝绿别名切换、先删后写幂等、断点续传、回退演练。

## 3. 关键决策表

| 决策点 | 选型 | 关键参数 | 理由 |
|---|---|---|---|
| 推理引擎 | TEI | `--dtype float16 --max-batch-tokens 16384 --max-client-batch-size 256 --max-concurrent-requests 64` | embedding 专用连续批处理；原生 OpenAI 兼容；vLLM 依赖重、Ollama 逐条不可接受、自研维护成本高 |
| 主模型 | bge-m3 | 1024 维、8192 token、FP16 ~1.1GB | 中英双语覆盖年报、参数量为 4B 的 1/7、吞吐高 5~10 倍、长表格 chunk 免截断 |
| 回退模型 | Qwen3-Embedding-4B | MRL 截 2048、FP16 ~8.5GB（INT8 ~4.5GB） | bge-m3 评测不达标时启用；2048 维可复用既有 mapping dims（须在降维重建前决策） |
| 接口形态 | 直连 TEI `/v1/embeddings` | 去 `dimension` 参数、read 30s、重试 3 次（1s/2s/4s） | 复用现有请求/响应解析；少一跳少故障点；降级由 Java 侧 provider 路由 + 健康检查完成 |
| 端口 | 8802 TEI；8801 保持 Python（rerank/eval） | — | 与既有服务不冲突 |
| 批次 | 客户端 batch 128 | 服务端按 max-batch-tokens 二次拆批（约 50 chunk/批） | 连续批处理内部合并，客户端无需过细 |
| 并发 | Java 侧 4~8 | `finsight.embedding.concurrency=8` | TEI 内部连续批处理，客户端并发只保证流水线，低于服务端 64 上限 |
| 限速 | Guava RateLimiter 令牌桶 | rate = 实测吞吐×0.8（初始 600~800 条/min），burst = 2× | 单 JVM 单调用方，无分布式需求；语义从"匹配 DashScope RPM"改为"匹配本地实测吞吐" |
| 队列 | Kafka 文件级任务 | topic/group/concurrency 可配 | 复用既有 topic/DLT；消费位移天然断点续传；消息仅元数据、chunk 消费端分页拉取 |
| 背压 | lag 监控告警（软背压） | lag>5000 或延迟>10min 告警；pause 人工确认 | 避免暂停消费引发分区再均衡抖动 |
| 缓存 | Redis String + byte[] template | key=`emb:{ver}:{md5(text)}`，TTL 30 天，maxmemory 8GB + allkeys-lru | 文本级复用；版本键隔离模型升级；不污染现有 RedisTemplate<String,Object> 键空间 |
| 索引 | 蓝绿别名切换 | 建 v2（dims=1024）→ 全量重向量化 → 切别名 → 旧索引保留 1 周 | mapping dims 不可改必须重建；`knowledge_base` 别名不动，检索层零改动 |
| 评测门禁 | `/eval/embedding-compare` | ~500 queries（34 中 + 20 英年报 GT），Recall@5/10/20、MRR、NDCG；降幅 >3% 不切换 | 以实测数据支撑切换决策与汇报口径 |
| 模型名 | 配置注入 | `modelVersion=bge-m3`（替换 `VectorizationService` 硬编码） | ES 记录真实模型、缓存版本键正确 |

## 4. 跨层冲突消解

1. **推理层与模型层选型**：两稿推荐一致（TEI + bge-m3），统一落地。第 5 稿"阶段一 Qwen3-4B（2048）止血"降级为回退路径：bge-m3 的一次索引重建（4~6h 机时）受评测门禁约束、成本可控，直接以 1024 为主选简化决策面。
2. **吞吐口径冲突（关键）**：平台层稿"600 条/秒 → 7~15 分钟"与模型层稿"bge-m3 300~800 条/s"均与推理层稿"4000~6000 token/s ≈ 800~1200 条/min"冲突（差 30~45 倍，系把 token/s 误作 条/s）。**统一口径**：以 token/s 实测推导条/min（chunk 均值 300~400 token），规划基线 **800~1,200 条/min，27 万 chunk ≈ 4~6 小时**；上线前用 TEI `/metrics` 实测校准，限速 rate 随之单点调整。简历口径只引用实测数。
3. **维度变更顺序（2048→1024）**：映射级变更强制顺序为：评测门禁（子集索引）→ 建 v2 索引（dims=1024）→ 全量重向量化（限速 + 断点续传 + 幂等）→ 别名原子切换 → 稳定一周删旧。评测用子集索引、不依赖全量重建，故**全量重建仅发生在模型定稿之后、全链路只发生一次**——这同时保住了"Qwen3-4B 免二次重建"作为回退路径的有效性（模型定稿前不降维重建）。缓存层以版本键 `emb:bge-m3:*` 与旧模型隔离，重建完成后 SCAN 清理旧版本键。
4. **端口与转发层**：第 2 稿"8801 Python 转发层"与第 1 稿"TEI 直连 8802"冲突 → 采用**直连**：TEI 1.6 原生支持 OpenAI 兼容接口，省一跳、少一个故障点；降级需求（TEI 宕机 → DashScope）由 Java 侧 provider 路由 + 健康检查实现，`application.yml` 单点切换，无需转发层。
5. **令牌桶与推理吞吐匹配**：rate = 实测×0.8（初始 600~800 条/min），burst = 2×；batch 128、并发 8 均低于 TEI 服务端上限（256 / 64），不会主动打爆；429/5xx 保留退避兜底。
6. **超时重试统一**：read 30s；指数退避 3 次（1s/2s/4s）；失败占比阈值 0.1 与批次失败隔离保留；Kafka 3 次消费失败进 DLT；失败批次置 null 记 skipped，重跑时缓存命中 ≈100%，即"重跑 ≈ 补传"。

## 5. 分层落地要点

- **推理层**：docker-compose 新增 tei 服务（gpus 直通、8802:80、模型缓存卷、`restart: unless-stopped`、`GET /health` 探活）。显存不足降 `--dtype int8`（质量损失 <1%）；无 GPU 退回 CPU TEI（吞吐降约 10 倍）或远程 API。
- **模型层**：`EmbeddingClient.callApiOnce` 删除 `requestBody.put("dimension", …)`；`embed(List, boolean isQuery)` 重载，Query 侧加 bge-m3 中文检索指令前缀（文档侧不加），`HybridSearchService` 检索路径改用 query 模式；`application.yml` 指向 `http://127.0.0.1:8802/v1`，model=bge-m3、dimension=1024、batch-size=128。TEI 默认 L2 归一化与 ES cosine 一致，客户端不再二次归一化。KNN 向量长度与索引 dims 强校验，不一致快速失败。
- **平台层**：新增 `VectorizeProperties`、`VectorizeTaskProducer`、`VectorizationConsumer`、`EmbeddingRateLimiter`、`VectorizeLagMonitor`；`FileProcessingConsumer` 解析成功后异步化（非 scannedOnly），解析与向量化解耦；`findByFileMd5` 改分页拉取。
- **缓存层**：新增 `EmbeddingVectorCache`（get/put/key 三方法）+ `RedisTemplate<String, byte[]>`（String/ByteArray 序列化器），读写超时 1s/2s，Redis 异常一律降级"未命中"直接计算；`EvalController.revectorize` 复用同路径自动获益；`enabled=false` 一键回退现状。

## 6. 端到端实施路线（每阶段可验证）

| 阶段 | 内容 | 工期 | 验证标准 |
|---|---|---|---|
| 0 基线 | 跑通 GT 子集（~500 queries）在 v4 上的 Recall/MRR 基线 | 0.5 天 | 基线指标入库 |
| 1 推理服务 | TEI 8802 + bge-m3，`/health`、`/v1/embeddings` 冒烟，`/metrics` 实测 token/s 与显存 | 0.5 天 | 健康检查通过；得到实测吞吐 |
| 2 模型层切换 | EmbeddingClient 改造、modelVersion 注入、es-mappings dims=1024（新 v2 模板）、yml 指向本地 | 1 天 | 单测/集成通过；测试索引可本地向量化入库检索 |
| 3 评测门禁 | 双模型各建子集索引（每报告 2~5k chunks），固定 BM25+Reranker 只换向量，输出 Recall@5/10/20、MRR、NDCG | 1~2 天 | 降幅 ≤3% → go bge-m3；劣化 → pivot Qwen3-4B（重复阶段 2~3）；再劣化 → 回滚 DashScope |
| 4 全量重建 | 建 v2（dims=1024）→ 限速全量重向量化（27 万 chunk、断点续传、先删后写）→ 别名原子切换 → 冒烟 → 旧索引保留一周删除 | 4~6h 机时 / 1 天人时 | 文档数与 MySQL 一致；抽查向量维度 1024；检索冒烟通过 |
| 5 平台层异步化 | VectorizeTaskProducer/Consumer + RateLimiter + LagMonitor，分页拉 chunk | 1~2 天 | 新上传走异步链路；lag 可见；DLT 重投可用；限速生效 |
| 6 缓存层 | EmbeddingVectorCache + byte[] template + 命中率指标 | 0.5~1 天 | 同文件重跑命中 ≈100%；增量复用率 >20% |
| 7 收尾 | 监控告警、回退演练（切 DashScope、切旧别名）、固化实测指标与汇报口径 | 0.5 天 | 回退演练成功；指标归档 |

总计约 6~8 人日（不含机时等待）。顺序逻辑：推理/模型先行（收益最大且解锁其余各层）→ 评测门禁在**任何全量重建之前** → 索引重建与平台异步化解耦可并行 → 缓存最后（主要服务增量与重跑）。

## 7. 风险与回退

| 风险 | 影响 | 缓解 | 回退 |
|---|---|---|---|
| bge-m3 检索质量劣化 | 检索层整体受影响 | 阶段 3 评测门禁先行，子集验证后再全量 | 改配置切回 DashScope；或 pivot Qwen3-Embedding-4B |
| 维度 2048→1024 需重建 | 迁移期服务中断 | 蓝绿别名 + 断点续传 + 幂等先删后写 | 旧索引保留一周，别名一键切回 |
| 本地服务宕机/GPU 异常 | 向量化中断 | 健康检查 + 批次失败隔离 + lag 告警（可选 pause） | Java 侧 provider 自动降级 DashScope；恢复后按位移续传 |
| 吞吐不及预期 | 全量重建超时 | 阶段 1 实测校准；限速/并发/批参数可调 | INT8（损失 <1%）、CPU TEI，或回归远程 API |
| 限速参数失配 | 打爆本地推理服务 | rate = 0.8×实测；429/5xx 退避兜底 | 单点调 rate 参数 |
| 缓存不一致/膨胀 | 命中旧向量 | 版本键隔离 + 只存"文本→向量" + TTL/LRU | `cache.enabled=false` 零代码回退 |
| 新旧向量混写 | 检索结果混乱 | 迁移期写新读旧，确认后原子切换 | 切回旧别名 |
| Qwen3-4B 显存不足 | 回退路径不可用 | INT8 量化（~4.5GB）或退回 bge-m3 | — |

## 8. 指标口径与汇报口径

- 规划基线（上线前以 `/metrics` 实测校准）：单卡 3090/4090，TEI bge-m3 FP16 约 4000~6000 token/s → **800~1,200 条/min**；27 万 chunk 全量重向量化 **4~6 小时**（DashScope 限流通道需数天，提升 10~20 倍）；增量场景（缓存命中为主）>3000 条/min，瓶颈转至 Redis mget 与 ES bulk。
- 简历口径（仅用实测数据支撑）："本地化部署 Embedding 推理服务（TEI + bge-m3，1024 维），单卡支撑 1,000+ 条/分钟批量向量化，27 万+ chunks 全量重建由数天降至 4~6 小时；Kafka 异步任务 + 令牌桶限速 + Redis 文本缓存 + 蓝绿切换，断点续传、一键回退；中英双语检索 Recall@10 持平/提升 X%（A/B 评测实测对比 text-embedding-v4）"。
