# 数据与评测管线（R5修订稿）

## 0. 评审回应（R4评审逐条，均采纳）
- A1改名漏项→采纳：application.yml L116"你是派聪明知识助手"（已实测确认）列入QA评测参数快照并作run_eval前置检查（grep无"派聪明"）；其余改名项归模块A，B不重复。
- A2 watch守卫→采纳：定序与守卫归A/06，B不涉。
- A3挂载点→采纳：归A；B仅保证citations schema含snippet/hitTerms供挂载。
- B1 set -e冲突→采纳：取消全局set -e，改步骤级容错＋样本级failed豁免（见步骤6）。
- B2干扰文档失实→采纳：实测data/pdf不存在，仅data/FinAR-Bench/pdf_data/pdf_data/（234份）；改按company_code∉10家抽样34份，与10份GT同批ingest、同批deleteByFileMd5清理。
- B3 exec分母→采纳：分母统一为全体样本，另单列执行成功率（见步骤5）。
- B4衔接缺口→采纳：实测ParseController(/api/v1/parse,multipart,已鉴权)与Kafka链路无eval接口、无HierarchicalChunker；8801/parse为新Python端点与旧端点并存，评测仅调8801；新增finsight.python-parse.*配置；触发接口定为POST /api/v1/eval/ingest；HierarchicalChunker标注模块2依赖交付。
- B5静默假数据→采纳：precheck加冒烟检索，运行中空结果占比>20%告警并附明细。
- B6两路径→采纳：解析直调8801不落库（无权限概念、天然隔离）；检索/问答经ingest生产链路（test-eval隔离）；顺序见步骤2/3。
- C1 snippet→采纳：展示snippet≤200由06截取，LLM上下文300不动，删"并存"表述。
- C2去重键→采纳：全链唯一键=(fileMd5,chunkId)，角标数=06 citations长度=评测命中口径。
- C3 calc schema→采纳：契约升级为process_steps逐项{step,value,unit}，与06计算面板对齐。
- C4页码元数据→采纳：字段清单（DocumentVector新增blockType/headingPath/pageNo/tableMarkdown/parentChunkId；EsDocument/SearchResult新增pageNo/headingPath/blockType/hitTerms；es-mappings/knowledge_base.json同步），归模块1/2交付，B只读校验，三元组由DocumentVector查得。
- C5 /preview→采纳：新增/page端点（fileMd5+pageNo，fileName可空），保留旧端点兼容file-preview.vue；B只出三元组。
- C6简历口径→采纳：新旧路=无rerank混合检索 vs 规则粗排+rerank精排；模块4 k=10接口带rerank开关，两路各算指标。
- C7 mark高亮→采纳：SearchResult/citations补hitTerms，依赖模块4/06透传。

## 1. 模块职责
一键执行三级评测（解析/检索/问答），报告落docs/eval/。只做数据准备、链路编排与指标计算，不做调参、训练与数据清洗；不拥有分块/向量化/rerank实现，仅经生产链路REST触发并消费契约。评测数据全部落test-eval命名空间（userId=test-eval、orgTag=eval），事后清理，不污染生产。

## 2. 与外部模块的接口
输入：dev.txt（table/instances/file_path，company_code在instances内）、pdf_data（按basename+company_code重映射）、FinQA dev.json；8801 /parse、/calc（返回{result,process_steps[{step,value,unit}],unit}，程序schema模块5产出、本模块ops白名单校验）；POST /api/v1/eval/ingest（模块2/3交付）；searchWithPermission(q,userId,k,rerank开关)。输出：docs/eval/{parse,retrieval,qa}/报告+明细JSON、run_eval.sh，报告头含数据版本/参数快照（含prompt版本）。对齐：gold=(fileMd5,chunkId)、chunkId=Integer；pageNo物理1基、bbox=pt左上原点；citations含snippet(≤200，06截取)与hitTerms。

## 3. 实施步骤
### 步骤1 数据准备 scripts/eval/prepare_datasets.py
产出parse/retrieval/finqa三集JSON：parse_gt按'# '切三大表→DataFrame；retrieval取task_type∈{fact,indicator}（120条），regex提取指标名/年份，ground_truth仅展示；file_path按basename+company_code重映射；FinQA答案清洗（去$、%→÷100）。参数：config.yaml（含中文注释）。
```python
def parse_gt(line: dict) -> dict:
    """按'# '切三大表Markdown→DataFrame，供解析/检索共用GT"""
    return {seg.splitlines()[0].lstrip('# '): md_to_df(seg)
            for seg in line['table'].split('\n# ')}
```
### 步骤2 入库 scripts/eval/ingest.py
10份GT+34份干扰（company_code∉10家抽样）→POST /api/v1/eval/ingest（内部走生产链路：ParseService→HierarchicalChunker(512/15%、table整块)→向量化→ES，HierarchicalChunker为模块2新建）；返回docId+chunk清单；gold回填以MySQL DocumentVector为准（含pageNo/headingPath）；deleteByFileMd5幂等，评测后清理。
### 步骤3 解析评测 scripts/eval/eval_parse.py
直调8801 /parse（不经ingest、不落库）；表格还原F1、单元格正确率（行按指标名最长公共子串>60%、列按年份正则对齐）、页文本召回、OCR字符准确率（扫描页PaddleOCR lang='ch'，字符级Levenshtein）；并发4；失败样本入豁免清单。
```python
def cell_accuracy(pred_df, gt_df) -> float:
    """对齐行列后逐格比较：去千分位、转float，算单元格数值正确率"""
    aligned = align_tables(pred_df, gt_df)  # 行(指标名)+列(年份)双匹配
    return sum(norm(a) == norm(b) for _, a, b in aligned) / len(aligned)
```
### 步骤4 检索评测 scripts/eval/eval_retrieval.py+EvalRetrievalRunner.java
调searchWithPermission(q,test-eval,10,rerank=true/false)取新旧两路；命中=(fileMd5,chunkId)∈gold且表内指标行命中；Recall@5/10、MRR、NDCG@10（rel∈{0,1}）；空结果占比>20%告警。EvalRetrievalRunner类级Javadoc注明职责/调用方，方法Javadoc含参数/返回。
```java
// 检索命中：前k条中gold二元组命中数/gold总数；空gold样本由调用方剔除
double recallAtK(List<SearchResult> hits, Set<GoldKey> gold, int k) {
    long hit = hits.stream().limit(k)
        .filter(h -> gold.contains(new GoldKey(h.getFileMd5(), h.getChunkId()))).count();
    return hit / (double) gold.size();
}
```
### 步骤5 问答评测 scripts/eval/eval_e2e.py+EvalE2ERunner
每条→模块5 NL2Program→ops白名单→8801 /calc→answer清洗后数值EM（相对误差≤1e-4或绝对差≤1e-2）；分母=全体样本（NL2Program失败/schema非法/执行失败均计失败），执行成功率=可执行样本中执行成功占比单列；RAGAS四指标（context=系统检索top5，与FinQA自带table无关，报告声明），采样≤50、缺key标skip。
```python
def em(pred: float, gold: float) -> bool:
    """数值EM：%已统一÷100；相对误差≤1e-4或绝对差≤1e-2"""
    return abs(pred - gold) <= 1e-4 * abs(gold) + 1e-2
```
### 步骤6 一键复跑 scripts/eval/run_eval.sh
run_eval.sh [parse|retrieval|qa|all]：不用全局set -e，步骤级容错（失败写logs/step-*.fail、续跑并标注）＋样本级failed豁免清单；前置检查（8801 /health、test-eval冒烟检索非空、/api/v1/eval/ingest可用、prompt无"派聪明"）不满足即报错；支持--dry-run；分步计时，all≤30分钟；环境变量PY_SERVICE_URL/ES_URL/MYSQL_URL；报告含数据版本/参数/指标表/失败Top10/新旧路对比/复跑命令。配置：finsight.python-parse.{base-url,connect-timeout,read-timeout,retry,max-concurrency}（application.yml新增，含注释）。

## 4. 验收点
解析：10家三大表跑通，F1≥0.85、单元格正确率≥0.90、页文本召回≥0.95，逐家明细+豁免清单；检索：120条新旧两路Recall@5/10、MRR、NDCG@10可复现，gold全为(fileMd5,chunkId)无空gold，空结果告警生效；问答：≥100条EM≥80%（分母全体）、执行成功率单列，RAGAS四指标有值（缺key标skip）；run_eval.sh all≤30分钟复跑成功；docs/eval/三类报告+明细JSON齐全，评测数据已deleteByFileMd5清理确认。

## 5. 风险与假设
pdf缺失/损坏→豁免清单不中断整体；模块2 HierarchicalChunker、模块4 rerank开关未交付→检索降级旧路、报告标"部分链路未就绪"、验收相应降级；RAGAS/Qwen3-Reranker缺key→skip；test-eval权限异常→空结果告警人工介入；FinQA无单位且exe_ans归一不一致→answer清洗（%÷100）为唯一口径并写入报告；34份干扰与10份GT同批清理防污染，隔离失败告警并人工介入。
