# FinSight RAG 检索 A/B 评测报告：text-embedding-v4 vs 本地模型（bge-m3 / Qwen3-Embedding）

- **日期**：2026-08-15
- **评测集**：FinAR-Bench retrieval_set（120 条 fact/indicator query）
- **链路**：同一解析/分块/检索管线，仅替换 embedding 模型；检索 API 经 `rerankEnabled` 与 `index` 参数隔离双模型索引
- **索引**：`knowledge_base`（text-embedding-v4，dims=2048）、`knowledge_base_bgem3`（bge-m3，dims=1024）、`knowledge_base_qwen3`（Qwen3-Embedding-0.6B，dims=1024）
- **命中口径**：ground_truth 数值键（|v|≥1 且非 1/100，1e-6 相对容差）或 指标名+年份 双条件；NDCG@10 按单相关文档 IDCG=1 归一（多命中 DCG 可 >1，两边同口径可比）

## 0. 结论速览

| 模型 | 部署 | 子集 R@5(rerank) | 全量 R@5(rerank) | 判定 |
|---|---|---|---|---|
| text-embedding-v4 | DashScope API | 0.450 | **0.450** | 基线 |
| bge-m3 | TEI 本地 | 0.458 | **0.292（劣化35%）** | ❌ 淘汰 |
| **Qwen3-Embedding-0.6B** | TEI 本地（cuda-latest） | **0.450（持平）** | 待全量 | ✅ 子集达标，待全量验证 |

**Qwen3-Embedding 系列与 v4 同源（阿里 Qwen 技术栈），子集检索质量持平（0.450），
是全量替换 v4 的首选候选；正式上线用云 GPU 跑 4B，全量验证后切换。**

## 1. 子集结果（GT-only，n=120，严格同语料对照）

| 指标 | v4 旧路 | bge-m3 旧路 | Qwen3-0.6B 旧路 | v4 新路(rerank) | bge-m3 新路 | **Qwen3-0.6B 新路** |
|---|---|---|---|---|---|---|
| Recall@5 | 0.408 | 0.375 | 0.383 | 0.450 | 0.458 | **0.450** |
| Recall@10 | 0.450 | 0.425 | 0.442 | 0.458 | 0.458 | **0.458** |
| MRR | 0.330 | 0.306 | 0.318 | 0.425 | 0.426 | **0.417** |
| NDCG@10 | 1.400 | 1.203 | 1.374 | 1.782 | 1.745 | **1.695** |
| 空结果占比 | 0% | 0% | 0% | 0% | 0% | **0%** |

> 注：v4 旧路 0.408 为严格子集（knowledge_base_v4eval）口径；v4 全量旧路为 0.267。
> rerank 新路 = 双路召回 + 规则粗排 + Qwen3-Reranker 精排；旧路 = 仅双路 + 规则粗排。

## 2. 全量对比（生产口径，28.3 万 chunks）

| 指标 | v4 全量(rerank) | bge-m3 全量(rerank) | 差异 |
|---|---|---|---|
| Recall@5 | **0.450** | 0.292 | **-35%（劣化）** |
| Recall@10 | **0.458** | 0.308 | -33% |
| MRR | **0.431** | 0.262 | -39% |

**bge-m3 全量劣化根因**（KNN 深排 2000 实验）：目标 GT 表格全部排在 rank 166~400+，
top50 被其他公司年报段落/表格占据——多语言通用模型对"复合财务长句 query"的向量区分度不足。
扩大候选窗口（recallK）无法补救（目标不在 300 候选内），rerank 只能重排已有候选。

## 3. 模型选型决策

- **bge-m3（多语言通用）**：子集持平但全量劣化 35% → 淘汰
- **Qwen3-Embedding（与 v4 同源）**：子集 rerank 路持平 v4（0.450）→ 首选，云 GPU 跑 4B 全量验证
- TEI 部署要点：**必须 cuda-latest 及以上镜像**（1.6 不支持 Qwen3 架构，实测报 unknown variant 'qwen3'）；
  Qwen3 需要 `1_Pooling/config.json`（last-token pooling）；MRL 默认 1024 维

## 4. 工程侧实测（推理服务）

| 维度 | DashScope text-embedding-v4 | TEI + bge-m3（3060） | TEI + Qwen3-0.6B（3060） |
|---|---|---|---|
| 实测吞吐 | 238 条/分钟（10/批限流） | ~2916 条/分钟（短文本） | **1076 条/分钟**（真实 chunk） |
| 全量 28.3 万估算 | 9.4~19.8 小时 | ~15 分钟 | ~4.4 小时 |
| 部署 | 远程 API（429/按量） | 本地 GPU | 本地 GPU（云 4B 更快） |

## 5. A/B 期间修复的问题

1. SearchController 未透传 `rerankEnabled`（双路对比失效）→ 新增参数 + `index` 参数
2. EvalController/VectorizationService 支持 `indexName` 指定评测索引；modelVersion 由配置注入
3. layout_parser 表格块 bbox=None 崩溃（camelot 缺失降级路径）→ 兜底 0 坐标
4. Python 服务需 `PYTHONPATH=_deps` 启用 camelot（本地离线包）
5. ES 磁盘水位触发新索引分片 UNASSIGNED / flood-stage 只读 → 清理磁盘 + 副本归 0
6. TEI 1.6 不支持 Qwen3 架构 → 换 cuda-latest 镜像 + 补 1_Pooling/config.json
7. v4eval 索引字段名 `isPublic` 与 Jackson 属性名 `public` 不兼容 → painless 重命名字段

## 6. 后续（云部署）

- 云 GPU 部署 TEI cuda-latest + Qwen3-Embedding-4B（FP16），见 `docs/10-云服务器部署-TEI-Qwen3.md`
- 全量 28.3 万重向量化（新索引）→ eval_retrieval 全量对比 v4 基线（0.450）→ 达标则蓝绿切换
- 一键部署脚本：`scripts/deploy_tei_cloud.sh`
