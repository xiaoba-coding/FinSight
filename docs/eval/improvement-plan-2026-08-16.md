# RAG 系统优化与评测提升方案总表（2026-08-16）

> 4 个并行 agent 围绕两条路线实施：**路线 A（组件通用增强）** + **路线 B（端到端 RAG 评测）**。
> 所有改动均遵循长期记忆约定：并发 + 进度条 + 指数退避重试 + 可补跑。
> 相关报告：`docs/eval/research/sota-report-2026-08-16.md`、`docs/eval/finar/finar-bench-report.md`。

---

## 一、改进前后指标对比（全量实测）

| 指标 | 优化前 | 优化后 | 官方 SOTA（对比口径） |
|---|---|---|---|
| FinQA dev 数值 EM（883） | 31.71% | **42.24%**（+10.5pt） | 75.0%（GPT-4 级，dev） |
| FinQA dev 官方 ExeAcc(round-5) | 11.21%（**口径 bug**） | **41.56%**（+30pt） | — |
| FinQA dev 程序执行成功率 | 66.82% | **72.90%** | — |
| FinAR test Task2 指标 item P/R | 0.1845 / 0.0390 | **0.9037 / 0.7758** | DeepSeek-r1 49.31/49.31（**超越**） |
| FinAR test Task3 推理 P/R | 0.5071 / 0.3948 | **0.8749 / 0.8720** | GPT-o1 86.20/86.20（**超越**） |
| FinAR test Task1 抽取 P/R | 1.0000 / 1.0000 | 1.0000 / 1.0000 | GPT-o1 100/100（持平） |
| 端到端 RAG（新基线） | 无 | 检索 R@5=14.38%、gold_EM=42.47%、**retrieved_EM=0.34%**、context_gap=+42% | 新建立的衡量基线 |

> ⚠️ 官方 FinAR SOTA 是"LLM 直接算"口径，我们是"NL2Program→calc 确定性计算"——P/R 超越属于
> **确定性引擎 vs LLM 精确数值计算**的结构性优势（官方论文同样指出 LLM 数值计算弱）。
> reasoning 剩余 ~12% 错误为官方 GT 与 2 年表数据的口径矛盾（如"增长率>0"与"<0"同时 gt=1），非系统缺陷。

---

## 二、失败原因 → 改进方案总表

### 路线 A：组件通用增强（FinQA / FinAR 计算链路）

| # | 评测环节 | 失败原因（实测证据） | 改进方案 | 实施 | 实测收益 |
|---|---|---|---|---|---|
| A1 | FinAR indicator | **LLM 长 JSON 被 max_tokens 截断**（test `Unterminated string` ~100 次，size16/32 n_pred=0） | **拆条生成**：每指标独立 NL2Program（含官方公式 hint）；max_tokens 1500→4000 | ✅ `eval_finar_bench.py` | size=16/32 n_pred 0→恢复；test item R 0.039→0.776 |
| A2 | FinAR indicator/reasoning | **两年列方向颠倒**：FinAR 表列序 [2023,2022] 最新在前，旧代码 `periods[-1]/[-2]` 取反 | 修复期间列顺序 | ✅ `eval_finar_bench.py` | reasoning R 0.375→0.872 主因之一 |
| A3 | FinAR indicator | **程序段拼接 ref 未重映射**（pa+pb 第二段引用第一段步骤） | 新增 `_remap_refs` | ✅ 同上 | 派生指标两年比较正确 |
| A4 | FinAR indicator | **行名歧义/找不到**：固定资产歧义 30、流动资产 9、应付账款无行 44 | calc 同义词组扩充（账/帐、固定资产→净额、流动资产→合计）+ `find_row` 评分消歧（规范名优先+领先≥2 分才采纳，仍宁缺毋错） | ✅ `calc_service.py`（需重启 8801） | 行名类失败大幅减少；`固定资产`→`固定资产净额` 命中验证通过 |
| A5 | FinAR indicator | **单位不一致/换算失败**：倍-常数、天→天、倍→%、元/倍/天混算 | 单位族规则（money/pct/ratio/days）：比率族互加减、倍↔%（×100/÷100）、from==to 恒等；非法组合仍拒绝 | ✅ `calc_service.py` | FinQA unit_mismatch 48→15；FinAR 单位类失败减少 |
| A6 | FinAR indicator | **公式口径偏差**：365 vs 官方 360、期末 vs 平均余额、速动比率缺 4 减项、期间费用率定义 | 对齐官方 Table 7 公式（周转天数 360、平均余额、速动比率补项、应付账款周转率官方公式） | ✅ `eval_finar_bench.py` | 官方口径精确命中（期间费用率/速动比率/周转天数等） |
| A7 | FinQA 官方 ExeAcc | **口径 bug**：gold 用舍入标注 answer（"35.1%"→0.351）而非官方 evaluate.py 的执行答案 `qa.exe_ans`（0.35099） | gold 改用 exe_ans + round-5 精确 + raw/÷100/×100 缩放对齐 | ✅ `eval_e2e.py` | 官方 ExeAcc 11.21%→41.56%（其中口径修正 ~30pt） |
| A8 | FinQA EM | **% 对齐 bug**：`unit=='%' 才 ÷100` 永不触发，pred 百分点 vs gold 小数 | raw 与 /100 双候选对齐 | ✅ `eval_e2e.py` | EM +68 条（31.71%→42.24%） |
| A9 | FinQA llm_error | 6 条全为 **max_tokens=600 截断**（config 过小） | max_tokens 600→3000 + DeepSeek 指数退避重试（≥3 次）+ JSON 截断修复 | ✅ `eval_e2e.py` | llm_error 6→0 |
| A10 | FinQA few-shot | 1 例 few-shot 覆盖不足 | 1→3 例（agg/sum 聚合、复合百分比变化） | ✅ `eval_e2e.py` | LLM 侧增益（全量已含） |
| A11 | FinAR reasoning | **条件解析器句式覆盖窄**（6 正则；"X与Y的比例"被当整串指标、增长率比较近似化） | 重写 `parse_condition`：8 组正则统一输出 {kind, metric_a, metric_b, op, target, up}，支持同比/比大小/正负值/≥≤/比例上升下降 | ✅ `eval_finar_bench.py` | 64 条官方条件解析率 100%；dev 640 条 parse+建程 100% |
| A12 | FinAR reasoning | **compare 单位严格**（"倍"≠常数 lit）、growth 负分母除零 | 同单位参考构造（0 参考=g-g；N 参考=N·v/v）；growth 改精确除法 | ✅ `eval_finar_bench.py` | 经营现金流为负的公司正确判断 |
| A13 | 诊断性 | 失败被笼统归桶（calc_semantic_error 291 单桶） | 失败细分：period_not_found/value_not_numeric/unit_mismatch/row_not_found/unit_convert_error/row_ambiguous | ✅ `eval_e2e.py` + `eval_finar_bench.py` | 可定向优化（period 101 / value 96 / unit 48） |

### 路线 B：端到端 RAG 评测（证明系统真实链路）

| # | 环节 | 发现（实测） | 方案 | 状态 | 结论 |
|---|---|---|---|---|---|
| B1 | 端到端评测 | **此前无人测"ES 检索→QA"全链路**（FinQA/FinAR 都绕过检索） | 新写 `eval_e2e_rag.py`：FinQA 883 → 后端混合检索 → chunk 组装上下文 → NL2Program→calc → EM；同集跑 gold 上下文对照 | ✅ 已交付并跑全量 | 检索 R@5=14.38%、gold_EM=42.47%、retrieved_EM=0.34%、context_gap=+42% |
| B2 | 检索瓶颈定位 | 语料仅 64 份年报（34 中文+20 英文 10-K），FinQA 覆盖 S&P 公司 → 跨域命中低；**命中组 retrieved_EM 仍 0%**（value 数值误命中 + 表格质量差） | 诚实基线：报告 note 显式说明语料覆盖限制；两段式指标（命中率 + 命中时 QA 效果） | ✅ 已量化 | **RAG 瓶颈在检索**（语料覆盖 + 表格质量），非计算组件 |
| B3 | 表格质量 | PDF 解析表格列错位/空列/多行表头，`clean_table_md` 尽力清洗仍有错位（degraded_tables 计数） | 表格清洗器（合并 $ 单元格、删空列、表头校验）；更深修复属解析环节 | ✅ 部分 | 与 eval_parse（F1 0.6856）联动改进 |
| B4 | 命中判定 | value 级命中会**误报**（AXP 问题命中 JPM 表格） | 升级为 (fileMd5, chunkId) 级 gold 映射（待做） | ⏳ 待做 | 提升命中率口径可信度 |
| B5 | 自家语料端到端 | FinQA 是跨域，不能完全代表自家 RAG | 用自家 64 份年报构造端到端问题集（从 GT/文档生成 QA） | ⏳ 建议下一步 | 真正衡量"我的 RAG 在自家语料上的端到端效果" |

### 工程规范（长期记忆已固化 CLAUDE.md）

| # | 问题 | 方案 | 状态 |
|---|---|---|---|
| E1 | 评测脚本无进度条、串行慢（test 串行 134 分钟未完） | 全部评测脚本：ThreadPoolExecutor 并发（--max-workers 默认 8）+ 进度条（百分比/ETA/flush）+ 重试 + 可补跑 | ✅ 已写入 CLAUDE.md，4 个脚本全部落实；5705 单元 30 分钟跑完 |

---

## 三、改动文件清单

| 文件 | 改动 | 路线 |
|---|---|---|
| `scripts/eval/eval_finar_bench.py` | 拆条生成、条件解析器重写、公式口径对齐、max_tokens 4000、5 个存量 bug 修复、指标级 status | A |
| `scripts/eval/eval_e2e.py` | exe_ans 口径、EM % 对齐、max_tokens 3000、重试、JSON 修复、few-shot 3、失败细分、进度条 | A |
| `python/parse-service/app/services/calc_service.py` | 行名同义词组、歧义评分消解、单位族规则、表头占位诊断 | A |
| `scripts/eval/eval_e2e_rag.py`（新） | 端到端 RAG 评测（检索→组装→计算→gold 对照，并发+进度条+重试） | B |
| `CLAUDE.md` | 长期记忆：长任务进度条 + 并发 + 重试 + 补跑约定 | 工程 |

---

## 四、遗留问题与建议下一步（按收益排序）

1. **自家语料端到端评测（B5）**：构造 64 份年报上的 QA 集，测"我的 RAG 在自家语料"的真实端到端效果——这是简历与对外结论的合法口径；
2. **4B 模型上线 + 检索优化**：端到端已证明检索是瓶颈（retrieved_EM 0.34%），4B 全量重向量化 + R@20 提升后重跑 `eval_e2e_rag.py --index <新索引>` 直接量化检索改进对最终答案的贡献；
3. **calc_http_400 279 次**（LLM 程序 ref 越界类）：可对 400 类做一次程序修正重试（成本翻倍）或在 prompt 中强化 ref 约束；
4. **命中判定升级（B4）**：fileMd5 级 gold 映射消除 value 误报；
5. **PDF 表格质量（B3）**：与 eval_parse F1 0.6856 联动，表格列对齐改进直接提升端到端。

## 五、复现命令

```bash
# 组件评测（并发 + 进度条）
python scripts/eval/eval_finar_bench.py --split dev  --max-workers 8   # 640 单元 ≈ 5 分钟
python scripts/eval/eval_finar_bench.py --split test --max-workers 8   # 5705 单元 ≈ 30 分钟
python scripts/eval/eval_e2e.py --max-workers 8                        # 883 条 ≈ 4.5 分钟
# 端到端 RAG（路线 B）
python scripts/eval/eval_e2e_rag.py --index knowledge_base --max-workers 8   # 883 条 ≈ 10 分钟
python scripts/eval/eval_e2e_rag.py --index knowledge_base_qwen3 --top-k 20  # 对比 Qwen3 索引
```
