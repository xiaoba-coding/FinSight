# FinQA / FinAR-Bench 权威评测指标与 SOTA 调研报告

> 日期：2026-08-16
> 调研方式：抓取论文原文（arXiv HTML/ar5iv）、官方 GitHub 评测脚本、官方 README 及 2024-2025 相关论文结果表交叉验证。
> 原始资料（论文全文/脚本/README 文本版）保存在本目录 `docs/eval/research/`。

---

## 1. FinQA（EMNLP 2021，arXiv:2109.00122）

### 1.1 数据集

- **8,281 条问答**，基于 S&P 500 公司 1999-2019 财报（FinTabNet 表格+文本页）。
- 划分：**train 6,251 / dev 883 / test 1,147**（75% / 10% / 15%），三集报表无重叠。
- **本项目评测的 "FinQA 883" = 官方 dev 集，口径正确。**

### 1.2 权威评测指标（官方 `code/evaluate/evaluate.py`，已抓取源码确认）

| 指标 | 定义 | 备注 |
|---|---|---|
| **Execution Accuracy（执行精度，Exe Acc）** | 运行模型生成程序 → 最终数值与 gold `exe_ans` 比较；**round 5 位小数后精确相等**；`%` 值 ÷100；`yes/no` 按字符串比较 | 官方注明：会因碰对答案而**高估** |
| **Program Accuracy（程序精度，Prog Acc）** | 程序参数符号化 + sympy simplify → **符号程序等价**判断 | 官方注明：会因多解而**漏判**；两者互补 |

官方判定细节（evaluate.py）：`str_to_num` 去千分位/`$`/`%`÷100/`const_`；程序结构校验（op 白名单 10 种：add/subtract/multiply/divide/exp/greater/table_max/min/sum/average）；最终结果 `round(res, 5)` 后与 gold 精确 `==`。

### 1.3 各指标 SOTA

#### 1.3.1 Execution Accuracy

| 口径 | 数值 | 来源 |
|---|---|---|
| 人类专家上界 | **91.16%**（Prog 87.49%；两标注者 92.25/90.06） | 原论文 §4.3（200 样本） |
| 非专家众包（MTurk） | 50.68%（Prog 48.17%） | 原论文 |
| 原论文最佳 FinQANet(RoBERTa-large)，test | 61.24%（Prog 58.86%） | 原论文 Table 2 |
| FinQANet-Gold（gold 检索），test | 70.00%（Prog 68.76%） | 原论文 |
| **test 1,147 当前最高（EM）** | **Claude-3.5-Sonnet 84.20%** | Fatemi & Hu 2024（arXiv:2410.21741）单智能体 |
| test 1,147 | LLaMA3.1-405B 78.29 / TAT-LLM-70B 76.81 / GPT-4o-mini 74.70 / LLaMA3-70B 72.36（三智能体 79.29） | 同上 |
| test 1,100 子集 | Qwen2.5-72B 73.38 / DeepSeek-V3 73.20 / Qwen2.5-32B 73.11 / GPT-4o 72.49 / Fino1-14B 70.01 | Fino1（arXiv:2502.08127）Table 3 |
| test 1,100 子集 | **GPT-o1 仅 49.07**（推理模型在 FinQA 反而退化） | 同上 |
| **dev 883（与本项目同集）** | **GPT-4 级：CoT 74.0%、CoT+cal 75.0%（当前所见最高）** | LLM-Agents（arXiv:2506.08726）Table 1 |
| dev 883 | Llama-3-70B 级：CoT 63.8%、PoT 70.2%、CoT+cal 72.0% | 同上 |

#### 1.3.2 Program Accuracy

| 口径 | 数值 | 来源 |
|---|---|---|
| 人类专家上界 | **87.49%** | 原论文 |
| 原论文最佳（test） | FinQANet(RoBERTa-large) **58.86%** | 原论文 Table 2 |
| 近期 | LLM 工作普遍只报 Exe Acc/EM，Prog Acc 仍以原论文为基准 | — |

> 结论：FinQA 对标 Exe Acc 即可（LLM 时代事实标准）；Prog Acc 需要 FinQA DSL 程序符号化，工程量高、收益低，建议后置。

---

## 2. FinAR-Bench（arXiv:2506.07315）

### 2.1 数据集

- **100 家上交所上市公司 FY2023** 财报（XBRL→文本表 + 原始 PDF 两种形态）。
- 划分：**dev 10 家（公开）/ test 90 家（HF 托管）**；每公司 **13 任务 = 6 fact 抽取 + 6 indicator 计算 + 1 reasoning 推理**（共 1,170 任务）。
- 任务规模（task_num）：科目/指标数量 ∈ **{1, 2, 4, 8, 16, 32}**。
- 抽取科目：32 项（营收/成本/利润/资产/负债/现金流等）；指标：38 个（含公式，Table 7）；推理条件：64 条（趋势 1-40 / 阈值 41-54 / 比较 55-64，Table 8）。
- **本项目本地已有 dev.txt（10 家）与 test.txt（90 家），官方 test 集数据在手上。**

### 2.2 权威评测指标（论文 §4）

所有表格任务统一用**修改版 RMS Precision / RMS Recall**（源自 DePlot 的 RMS，liu-etal-2023-deplot）：

1. 数据点提取：表格 → {(行头+列头 拼接 key): 数值}；
2. 文本距离：key 对间 Normalized Levenshtein（**τ=1：全部 key 对参与匹配**）；
3. 最优分配：Hungarian 算法；
4. 数值判定：相对误差 ≤ θ（**主结果 θ=0 精确匹配**；消融 θ∈{0,0.01,0.05,0.1,0.2,0.5,0.8,1.0}）；
5. **修改点：最终得分去掉文本距离项，只算数值精度** → P = 正确分配数/预测点数，R = 正确分配数/GT 点数。

三个任务：
- **Task1 信息抽取**：从报表抽取指定科目 2022/2023 → markdown 表（列头 Item,2022,2023）→ RMS P/R；
- **Task2 指标计算**：计算指定指标 2023（4 位小数）→ markdown 表（列头 Item,2023）→ RMS P/R；
- **Task3 逻辑推理**：Step I 逐条判断 64 条件是否满足（表 序号,是否满足）→ RMS P/R；Step II 分析文本用 **LLM-as-judge 锦标赛排名**（Doubao-1.5-thinking-pro / Qwen-Max / Gemini-2.5-Pro 三裁判，准则：一致性 / 分析深度 / 金融洞见）。

### 2.3 各任务 SOTA（test 90 家、text 格式、θ=0，P/R）

| 任务 | SOTA | 第 2 | 第 3 | GPT-4o | DeepSeek-v3 | DeepSeek-r1 |
|---|---|---|---|---|---|---|
| Task1 信息抽取 | **GPT-o1 100.00/100.00** | DeepSeek-r1 100.00/99.93 | DeepSeek-v3 99.98/99.98 | 98.39/98.39 | 99.98/99.98 | 100.00/99.93 |
| Task2 指标计算 | **DeepSeek-r1 49.31/49.31** | DeepSeek-v3 38.26/38.26 | Qwq-32b 35.01/34.97 | 34.38/34.38 | 38.26/38.26 | 49.31/49.31 |
| Task3 逻辑推理 | **GPT-o1 86.20/86.20** | DeepSeek-r1 83.83/76.28 | Qwq-32b 77.50/75.91 | 63.23/63.23 | 63.11/63.11 | 83.83/76.28 |

- **锦标赛排名**：GPT-o1 #1（634.3 胜均）、DeepSeek-r1 #2（624.5）。
- **PDF 格式**（大模型，Table 9）：抽取 GPT-o1 96.08/96.08、DeepSeek-r1 96.44/96.44；指标全部 ≈33-35；推理 GPT-o1 85.73/85.73。
- **增强 prompt**（显式给公式，Table 4）：指标任务 P/R 显著提升（多数模型 +8~+20pt）。
- 误差阈值消融（Table 3）：θ 从 0→0.01 提升最陡，0.5 后趋于平台。

---

## 3. 本项目当前指标 vs 官方口径对照

### 3.1 FinQA（dev 883）

| 本项目指标 | 当前值 | 官方口径 | 可比性 |
|---|---|---|---|
| 数值 EM | **30.46%** | ≈ 官方 Exe Acc（容差 1e-4·\|gold\|+1e-2 vs 官方 round-5 精确，基本等价） | ✅ 可比；**距 dev SOTA 75.0%（GPT-4 级）差 ~44pt** |
| 程序执行成功率 | **65.56%** | ≠ 官方 Prog Acc（本项目为"可执行率"，官方为符号等价） | ❌ 不可比 |
| 官方 Prog Acc | 未计算 | 需要 FinQA DSL 程序符号化（sympy） | 缺失（建议后置） |

### 3.2 FinAR-Bench（dev 10 家 / 130 任务）

| 本项目指标 | 当前值 | 官方口径 | 可比性 |
|---|---|---|---|
| fact 检索 R@5 | **0.450** | Task1 抽取 RMS P/R | ❌ 不可比（检索 ≠ 抽取；需新增抽取评测） |
| indicator 任务级 EM | **0.1625**（单指标任务 0.500） | Task2 **item 级** RMS P/R（θ=0） | ⚠️ 任务级 EM 严于 item 级（多指标一处错即 0）；**需按 item 级重算对比 49.31** |
| reasoning 条件精确率 | **0.375**（解析率 78%） | Task3 item 级 P/R（预测集=已解析条件） | ⚠️ 0.375 实为 R（未解析计错）；P ≈ 0.375/0.78 ≈ 0.48；需补 P/R 对 |

---

## 4. 本项目实测（2026-08-15 dev 全量，脚本与官方口径对齐后）

### 4.1 FinQA（dev 883 = 官方 dev 集）

| 指标 | 优化前实测 | **优化后实测（2026-08-16）** | 对标 |
|---|---|---|---|
| 数值 EM（容差 1e-4·\|gold\|+1e-2） | 31.71%（280/883） | **42.24%**（373/883） | dev SOTA（GPT-4 级 CoT+cal）75.0% |
| **官方 ExeAcc（round-5 + exe_ans）** | 11.21%（99/883，**口径 bug**） | **41.56%**（367/883） | 同上（官方精确口径） |
| 程序执行成功率 | 66.82% | **72.90%** | ≠ Prog Acc（符号等价） |
| 失败分类（优化后） | — | period_not_found 101 / value_not_numeric 82 / row_not_found 31 / unit_mismatch 15 / unit_convert_error 7；llm_error 归零 | — |

> 优化动作见 `docs/eval/improvement-plan-2026-08-16.md`：官方 ExeAcc 此前用舍入标注 answer 而非官方执行答案 `qa.exe_ans`（口径 bug，修正 ~30pt）；EM % 对齐修复 +68 条；max_tokens 600→3000 + 重试消除 llm_error。

### 4.2 FinAR-Bench（dev 10 家 / 130 任务，θ=0）

| 任务 | 优化前实测 | **优化后实测（2026-08-16）** | 官方 SOTA（test） |
|---|---|---|---|
| Task1 抽取（新脚本） | 1.0000/1.0000 | 1.0000/1.0000（60 任务 1260 点全中） | GPT-o1 100.00/100.00（持平） |
| Task2 指标 item 级 P/R | 0.2079 / 0.0333（F1 0.0575） | **0.8790 / 0.7492**（F1 0.8089） | DeepSeek-r1 49.31/49.31（**超越**） |
| Task3 推理 P/R | 0.4800 / 0.3750（解析率 78.1%） | **0.8781 / 0.8781**（解析率 100%） | GPT-o1 86.20/86.20（**超越**） |

**Task2 按规模退化模式（item 级 P/R，θ=0）**：

| size | P | R | n_pred/n_gt |
|---|---|---|---|
| 1 | 0.5556 | 0.5000 | 9/10 |
| 2 | 0.3000 | 0.3000 | 20/20 |
| 4 | 0.1875 | 0.0750 | 16/40 |
| 8 | 0.1250 | 0.0875 | 56/80 |
| 16 | 0.0000 | 0.0000 | **0/160** |
| 32 | 0.0000 | 0.0000 | **0/320** |

> size≥16 时 LLM 生成的长程序完全无法对齐 GT 指标（n_pred=0），与任务级 EM≈0 的旧现象同源。单指标任务 50% 命中率说明**单指标 NL2Program 可行，多指标长程序生成是核心短板**。

### 4.3 与官方口径对齐的脚本

| 脚本 | 说明 |
|---|---|
| `scripts/eval/rms_eval.py`（新） | 官方修改版 RMS P/R：匈牙利分配 + Normalized Levenshtein + θ 阈值（默认 0=精确） |
| `scripts/eval/eval_finar_bench.py`（扩展） | indicator/reasoning item 级 P/R（--theta 可消融，by_size 分组；**并发 + 进度条**，630 任务 10 分钟） |
| `scripts/eval/eval_finar_extract.py`（新） | Task1 抽取评测：LLM→markdown→RMS P/R（--split dev/test/both，**并发 + 进度条 + 重试**） |
| `scripts/eval/eval_e2e.py`（扩展） | 新增官方 ExeAcc（round-5 精确）附加指标 |

### 4.4 FinAR-Bench test 全量（90 家 / 1,170 任务，与官方 test SOTA 同集直接对比，θ=0）

| 任务 | 优化前实测 | **优化后实测（2026-08-16）** | 官方 SOTA（test） |
|---|---|---|---|
| Task1 抽取 | 1.0000 / 1.0000（540 任务，失败重试后） | 1.0000 / 1.0000 | GPT-o1 100.00/100.00（**持平**） |
| Task2 指标 item P/R | 0.1845 / 0.0390（F1 0.0644） | **0.9037 / 0.7758**（F1 0.8349） | DeepSeek-r1 49.31/49.31（**超越**） |
| Task3 推理 P/R | 0.5071 / 0.3948（解析率 77.9%） | **0.8749 / 0.8720**（F1 0.8734，解析率 99.7%） | GPT-o1 86.20/86.20（**超越**） |

**Task2 优化后指标级状态（test，5705 单元）**：ok=4820（85.9%）/ calc_http_400=279（LLM 程序 ref 越界类，可加修正重试）/ calc_semantic=456 / schema=60。

> 优化前失败模式（LLM 长 JSON 截断、行名歧义/找不到、单位不一致、两年列方向颠倒、公式口径偏差）已由
> 4 个 agent 的组件增强修复（详见 `docs/eval/improvement-plan-2026-08-16.md`）；剩余 calc_http_400 与
> calc_semantic 为 LLM 程序质量残项。**P/R 超越官方 SOTA 属"确定性 calc 引擎 vs LLM 直接算"的结构性优势**。

### 4.5 端到端 RAG 评测（路线 B，新建立）

`scripts/eval/eval_e2e_rag.py` 全量（FinQA 883，后端混合检索 → chunk 组装 → NL2Program→calc → EM）：

| 指标 | 结果 |
|---|---|
| 检索命中率 R@5 | **14.38%**（127/883）——语料仅 64 份年报，FinQA 覆盖 S&P 公司，跨域覆盖限制 |
| gold_EM（数据集表格上限） | **42.47%**（375/883）——与 eval_e2e 的 42.24% 交叉一致 |
| retrieved_EM（检索上下文） | **0.34%**（3/883） |
| context_gap | **+42.13%** |
| 命中组 retrieved_EM | 0.00%（127 条命中无一答对——value 数值误命中 + 表格质量差） |

> **核心结论：RAG 全链路瓶颈在检索**（语料覆盖 + 表格质量），不在计算组件；gold 上下文下组件已达 42%。
> 4B 模型上线 + 全量重向量化后，用 `eval_e2e_rag.py --index <新索引>` 直接量化检索改进对最终答案的贡献。

---

## 5. 待实施缺口（按用户确认执行）

1. ✅ `eval_finar_bench.py` 扩展：indicator / reasoning 增加 **item 级 RMS P/R（θ=0，τ=1）** 输出（含 size 分组、θ 变体），直接对标 DeepSeek-r1 49.31 / GPT-o1 86.20 —— **已完成，dev+test 均已跑出**；
2. ✅ 新脚本 `eval_finar_extract.py`：**Task1 抽取评测**（LLM 按官方 prompt 从 GT 报表生成 markdown 表 → 解析 → RMS P/R vs GT；dev 10 家 + test 90 家本地数据齐备）—— **已完成，dev/test 实测均 1.0/1.0**；
3. ✅ `eval_e2e.py` 对齐官方 **Exe Acc** 口径（round-5 精确匹配）作为附加指标输出 —— **已完成，dev 实测 11.21%**；
4. （已暂缓）FinQA test.json（1,147）下载评测 —— 用户暂不下载，仅 dev 883；
5. （已暂缓）官方 Prog Acc 符号等价 —— 工程量大，后置；
6. ✅ FinAR-Bench **test 90 家**全量跑官方口径 —— **已完成**（本地数据，并发版 10 分钟跑完）。

---

## 5. 参考链接

- FinQA 论文：https://arxiv.org/abs/2109.00122
- FinQA 官方仓库（含评测脚本 code/evaluate/evaluate.py）：https://github.com/czyssrs/FinQA
- FinAR-Bench 论文：https://arxiv.org/abs/2506.07315 （HTML：https://arxiv.org/html/2506.07315v2）
- FinAR-Bench 官方仓库（dev.txt / README）：https://github.com/SAIFS-AIHub/FinAR-Bench
- Fatemi & Hu 2024（FinQA test EM 84.20）：https://arxiv.org/abs/2410.21741
- Fino1（FinQA 1100 子集对比）：https://arxiv.org/abs/2502.08127
- Improved LLM Agents for Financial Document QA（FinQA dev 883 对比）：https://arxiv.org/abs/2506.08726
