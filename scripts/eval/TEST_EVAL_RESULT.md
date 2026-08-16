# FinSight RAG M4 三级评测管线 —— 测试结果与实现要点（TEST_EVAL_RESULT.md）

> 生成时间：2026-08-14；对应代码：`scripts/eval/`（全部带中文注释）。
> 系统状态：8801 解析/计算服务在线（/parse /calc /rerank），8081 后端在线（登录/混合检索可用），
> DeepSeek key 可用（application.yml `deepseek.api.key`，真实调用成功）。

---

## 一、交付文件清单

| 文件 | 职责 |
|---|---|
| `scripts/eval/prepare_datasets.py` | FinAR-Bench dev.txt + FinQA dev.json → `datasets/*.json` 缓存（parse_gt / retrieval_set / pdf_paths / finqa_set） |
| `scripts/eval/eval_parse.py` | 解析评测：直调 8801 /parse，表格还原 F1 / 单元格正确率+覆盖率 / 页文本召回，报告+豁免清单 |
| `scripts/eval/eval_retrieval.py` | 检索评测：retrieval_set 120 条 query 新旧两路（rerankEnabled=true/false）对比，Recall@5/10、MRR、NDCG@10，GT 入库前置检查 + 命中规则自测 |
| `scripts/eval/eval_e2e.py` | 问答/计算评测：DeepSeek NL2Program → 白名单预检 → 8801 /calc → 数值 EM，失败原因分类 |
| `scripts/eval/run_eval.sh` | 一键复跑 [parse\|retrieval\|qa\|all]，步骤级容错、前置检查、分步计时、汇总 report-YYYYMMDD.md |
| `scripts/eval/common.py` | 共享工具：配置加载、DeepSeek key 正则提取、数值/文本清洗、登录、报告写入 |
| `scripts/eval/config.yaml` | 共享参数（端口/路径/阈值/并发，带中文注释） |
| `scripts/eval/datasets/*.json` | 数据准备产物（缓存，可 `--refresh` 重算） |
| `docs/eval/parse|retrieval|qa/report-*.json` | 三级评测报告 + 逐样本明细 |

## 二、冒烟测试结果（实测）

### 2.1 数据准备（prepare_datasets.py --refresh）
- FinAR-Bench：**10 家 / 30 张表 / 1610 行** GT（PDF 缺失 0 份）；
- 检索样本：**120 条**（fact=60 + indicator=60，task 作 query、ground_truth 作答案）；
- FinQA：**883 条**，非数值答案 25 条（2.8%，"no"/"yes"/"" 等，EM 计失败）；
- 答案清洗实测：`"127.40"→127.4`、`"93.5%"→0.935`、`"$ 40444920\n"→40444920.0`（含字面量 `\n` 的脏值已处理）、`"$ 108 million"→1.08e8`。

### 2.2 解析评测（eval_parse.py）
**冒烟 --limit 1（公司 603421）**：

| 指标 | 结果 | 说明 |
|---|---|---|
| 表格还原 F1 | **0.6870**（P=0.5819 R=0.8385） | 解析表含母公司报表 + 更多明细行，P 被压低；行对齐 LCS>0.6 精确匹配优先 |
| 单元格正确率 | **0.9085** | 对齐行列后逐格比较（去千分位转 float，1e-9 相对容差） |
| 单元格覆盖率 | **0.5259** | GT 大量 "0.00" 格在解析表中为空（缺失不进入正确率分母） |
| 页文本召回 | **1.0000** | 解析 pageNo 数 / pypdf 物理页数 |

**全量 10 家（report-full.json）**：

| 指标 | 结果 |
|---|---|
| 表格还原 F1 | **0.6856**（P=0.5799 R=0.8385，10 家 / 豁免 0） |
| 单元格正确率 | **0.8977** |
| 单元格覆盖率 | **0.5685** |
| 页文本召回 | **1.0000**（10/10 家） |

逐家（F1 / acc / cov 均稳定）：600225 0.682/0.869/0.593 · 600569 0.680/0.886/0.489 ·
600626 0.687/0.882/0.596 · 600933 0.687/0.900/0.593 · 603201 0.685/0.882/0.563 ·
603228 0.687/0.931/0.593 · 603313 0.687/0.913/0.596 · 603316 0.687/0.907/0.559 ·
603421 0.687/0.908/0.526 · 603707 0.687/0.897/0.578（页文本召回全部 1.00）。

已知误配样例（诚实计入）：`资产减值损失` 符号约定差异（GT 363,611.09 vs 报表 -363,611.09）、
`长期负债合计` 与报表 `非流动负债合计` 命名差异（LCS>0.6 规则下归为同一行）。

### 2.3 检索评测（eval_retrieval.py）
- **命中规则自测 5/5 通过**：数值命中（`131,220,189.16`）、名称+年份命中（指标名+2023）、
  无命中反例均判定正确 —— 指标机本身验证无误；
- 前置检查：**GT 入库率 0/10** ⚠️ —— 10 家 GT PDF 未在检索索引中（后端 `/api/v1/eval/ingest`、
  `/api/v1/search/delete` 对当前账号返回 **403**，ingest 链路未交付/无权限），
  库内为其它公司年报语料；
- **全量 120 条（report-full.json）**：旧路（无 rerank）与新路（rerank）两路指标均为 0
  （R@5/R@10/MRR/NDCG@10），空结果占比 5.0%（未超 20% 告警线），报告标注"部分链路未就绪"。
  即：当前数字反映的是"GT 未入库"这一环境事实，而非检索算法本身的度量 ——
  待 ingest 链路可用后直接重跑即可得到真实新旧对比指标。

### 2.4 问答/计算评测（eval_e2e.py，真实 DeepSeek 调用）
**冒烟 --limit 3**：

| 指标 | 结果 |
|---|---|
| 数值 EM（分母=全体） | **66.67%**（2/3） |
| 执行成功率（可执行样本） | **66.67%**（2/3） |
| 失败分类 | calc_semantic_error=1（LLM 程序 `div→倍` 后再减常数，calc 单位一致性校验拒绝，属语义失败） |

样例：`american express 平均支付量` 程序 2×lookup+div → pred=127.4 = gold ✓；
`canada 占总储量比例` → pred=0.2469 = gold（24.69% ÷100 口径 ✓）。

**扩展 --limit 20**：

| 指标 | 结果 |
|---|---|
| 数值 EM（分母=全体） | **65.00%**（13/20） |
| 执行成功率（可执行样本） | **80.00%**（16/20） |
| 失败分类 | em_ok=13 / calc_semantic_error=4 / em_mismatch=3 |

说明：20 条中 4 条程序语义失败（calc 单位一致性拒绝等）、3 条 EM 不等（含单位量级类难题），
全部按"分母=全体样本"计入 EM；执行成功率单列。

## 三、各指标可算性说明

| 指标 | 是否可算 | 口径/注意 |
|---|---|---|
| 表格还原 F1 | ✅ 可算 | 行对齐（LCS>0.6、精确优先、全局贪心）+ 列对齐（年份正则）；P=匹配行/解析行、R=匹配行/GT行；解析块按行名重叠度归属 GT 表类型、多块合并 |
| 单元格数值正确率 | ✅ 可算 | 对齐行列后逐格比较；缺失格不计入分母（单列覆盖率）；"0.00" vs 空 → 覆盖率损失 |
| 页文本召回 | ✅ 可算 | pypdf 物理页数 vs 解析 pageNo 数，上限 1.0；pypdf 已装 |
| Recall@5/10、MRR、NDCG@10 | ✅ 可算 | rel∈{0,1}、单 gold 假设（IDCG=1）；命中=数值键（|v|≥1 且非 1/100，1e-6 容差）或 指标名+年份 |
| 数值 EM | ✅ 可算 | \|pred-gold\| ≤ 1e-4·\|gold\| + 1e-2；% 答案 gold 已 ÷100，calc 返回 unit=% 时 pred 同步 ÷100 |
| 执行成功率 | ✅ 可算 | 单列：可执行样本（合法程序并调 calc）中执行成功占比 |
| 空结果告警 | ✅ 可算 | 空结果占比 > 20% 告警（当前两路 0%，未触发） |

## 四、环境限制与遗留问题

1. **GT PDF 未入库（检索评测有效性的前置未满足）**：实测 10 家 GT 的区分度数值在检索
   索引中 0 命中；后端 `/api/v1/eval/ingest`、`/api/v1/search/delete` 返回 403（账号无权限 /
   ingest 链路为模块 2/3 交付项）。当前检索评测只能反映"对库内现有语料的召回"，
   报告已通过 `gt_index_precheck` 前置检查 + "部分链路未就绪"标注暴露该状态；
   待 ingest 链路可用后（或换有权限账号）直接重跑 `run_eval.sh retrieval` 即可得到真实指标。
2. **FinQA 表格 $ 前缀**：33% 单元格含 `$`，calc 引擎 `_parse_cell` 不识别 → 数据准备阶段
   已做归一化（`$ 2457 → 2457`），行标签原样保留；属数据清洗，非系统修改。
3. **FinQA 单位量级答案**（10 条，如 `$ 108 million`）：表格列头含 "( billions )" 但 calc
   引擎不解析列头单位，需程序显式 unit_convert 才能对齐，预期多数 EM 失败（诚实计入）。
4. **% 答案口径**（492 条，56%）：gold 统一 ÷100（设计稿唯一口径）；calc 返回 unit=% 时
   pred 同步 ÷100 对齐；报告 meta 已声明。
5. **非数值答案**（25 条）：gold=None → 计 EM 失败，分类 gold_non_numeric。
6. **run_eval.sh 本沙箱无法执行**：Windows 沙箱禁命名管道，Git Bash/WSL 均无法启动
   （signal pipe Win32 error 5，属沙箱边界非脚本问题）；脚本已通过人工逐行审查，
   内嵌汇总 Python 已单独提取实测通过（生成 report-YYYYMMDD.md 正常）。请在
   Git Bash / WSL / Linux 环境运行 `bash run_eval.sh [parse|retrieval|qa|all]`。
7. **indicator 类检索 query 天然低召回**：其 ground_truth 为计算比值（如 0.056），
   文档内无对应数值，报告按 task_type 分组呈现（fact / indicator 分开）。
8. **RAGAS 四指标未纳入本版**：任务范围仅为 NL2Program→calc→EM；RAGAS 需 LLM-as-judge
   与系统检索 top5 上下文，留作后续扩展（docs/08-评测方案.md §4.3 提及）。

## 五、复跑命令

```bash
# 全量（准备 + 三级）
cd scripts/eval && bash run_eval.sh all
# 单级 / 冒烟
python prepare_datasets.py --refresh
python eval_parse.py --limit 1
python eval_retrieval.py --limit 3 && python eval_retrieval.py --selftest
python eval_e2e.py --limit 3
```
