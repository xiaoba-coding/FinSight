package com.yizhaoqi.smartpai.service.calc;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.yizhaoqi.smartpai.client.DeepSeekClient;
import com.yizhaoqi.smartpai.entity.SearchResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.web.reactive.function.client.WebClient;

import java.util.*;

/**
 * 财务计算引擎服务（模块05）
 *
 * 链路：意图分类（classify，恒一次）→ 证据构建表格 → NL2Program（DeepSeek 生成结构化程序）
 * → 8801/calc 沙箱执行（pandas/Decimal）→ CalcResult（附计算过程）。
 *
 * 确定性计算不落 LLM：LLM 仅生成程序，数值由 Python 引擎精确执行（主控裁决 #3）。
 * 传输失败重试 1 次；语义失败（除零/表不存在）不重试，message 透传降级 QA。
 */
@Service
public class CalcService {

    private static final Logger logger = LoggerFactory.getLogger(CalcService.class);

    /** op 白名单（与 Python 端一致） */
    private static final Set<String> ALLOWED_OPS = Set.of(
            "lookup", "div", "mul", "add", "sub", "compare", "agg", "unit_convert");

    private final CalcIntentClassifier intentClassifier;
    private final DeepSeekClient deepSeekClient;
    private final WebClient pythonClient;
    private final ObjectMapper objectMapper = new ObjectMapper();

    public CalcService(CalcIntentClassifier intentClassifier,
                       DeepSeekClient deepSeekClient,
                       @Value("${finsight.python-parse.base-url}") String pythonBaseUrl) {
        this.intentClassifier = intentClassifier;
        this.deepSeekClient = deepSeekClient;
        this.pythonClient = WebClient.builder()
                .baseUrl(pythonBaseUrl)
                .codecs(cfg -> cfg.defaultCodecs().maxInMemorySize(8 * 1024 * 1024))
                .build();
    }

    /**
     * 意图分类（ChatHandler 单点调用，分类次数恒 1）
     *
     * @param question 用户问题
     * @return CALC 或 QA
     */
    public CalcIntent classify(String question) {
        return intentClassifier.classify(question);
    }

    /**
     * 执行确定性计算：NL2Program → 8801/calc 沙箱执行
     *
     * @param req 计算请求（问题 + 检索证据）
     * @return 计算结果（calculable=false 时 message 含原因，调用方降级 QA）
     */
    public CalcResult calculate(CalcRequest req) {
        // 1. 从证据构建计算表格（同表多 chunk 按 pageNo 拼接、表头去重）
        Map<String, String> tables = buildTables(req.evidences());
        if (tables.isEmpty()) {
            logger.warn("计算证据中无表格，无法计算: {}", req.question());
            return CalcResult.failure("检索结果中无可用财务表格");
        }

        // 2. NL2Program：DeepSeek 生成结构化程序（LLM 不计算数值）
        List<Map<String, Object>> program = generateProgram(req.question(), tables.keySet());
        if (program == null || program.isEmpty()) {
            return CalcResult.failure("程序生成失败，无法确定性计算");
        }

        // 3. 表名归一：LLM 可能用"利润表"而实际表名是"合并利润表"/"一、营业总收入"等，做包含+内容特征匹配
        normalizeProgramTableNames(program, tables);

        // 4. 调用 8801/calc 沙箱执行（传输失败重试 1 次；语义失败不重试）
        return execute(program, tables);
    }

    /**
     * 表名归一：将 program 中的 table 名匹配到可用表名
     * 匹配顺序：精确 → 包含 → 表格内容特征（利润表/资产负债表/现金流量表）
     *
     * @param program   计算程序（原地修改 table 字段）
     * @param available 可用表名集合
     */
    private void normalizeProgramTableNames(List<Map<String, Object>> program, Map<String, String> tables) {
        for (Map<String, Object> step : program) {
            Object table = step.get("table");
            if (table == null) {
                continue;
            }
            String name = table.toString().trim();
            if (tables.containsKey(name)) {
                continue;
            }
            // 包含匹配："利润表" 命中 "合并利润表" / "母公司利润表"
            String resolved = null;
            for (String candidate : tables.keySet()) {
                if (candidate.contains(name) || name.contains(candidate)) {
                    resolved = candidate;
                    break;
                }
            }
            // 内容特征匹配：表格 headingPath 可能被误标（如"一、营业总收入"），按内容推断表类型
            if (resolved == null) {
                resolved = resolveTableByContent(name, tables);
            }
            if (resolved != null) {
                logger.info("表名归一: {} -> {}", name, resolved);
                step.put("table", resolved);
            }
        }
    }

    /**
     * 按表格内容特征推断表类型（headPath 误标时的兜底）
     *
     * @param llmTableName LLM 使用的表名（含"利润表/资产负债表/现金流量表"等）
     * @param tables       可用表名 → Markdown 内容
     * @return 匹配的表名；未找到返回 null
     */
    private String resolveTableByContent(String llmTableName, Map<String, String> tables) {
        // 表类型 → 特征词（命中 ≥2 个即视为该类型）
        Map<String, List<String>> typeKeywords = Map.of(
                "利润表", List.of("营业总收入", "净利润", "营业利润", "营业成本", "每股收益"),
                "资产负债表", List.of("资产总计", "负债合计", "所有者权益", "货币资金", "存货"),
                "现金流量表", List.of("经营活动产生的现金流量", "投资活动产生的现金流量",
                        "筹资活动产生的现金流量", "现金及现金等价物"));

        for (Map.Entry<String, List<String>> type : typeKeywords.entrySet()) {
            if (!llmTableName.contains(type.getKey())) {
                continue;
            }
            // 在可用表中找含 ≥2 个该类型特征词的表
            for (Map.Entry<String, String> candidate : tables.entrySet()) {
                String content = candidate.getValue() == null ? "" : candidate.getValue();
                int hits = 0;
                for (String kw : type.getValue()) {
                    if (content.contains(kw)) {
                        hits++;
                    }
                }
                if (hits >= 2) {
                    return candidate.getKey();
                }
            }
        }
        return null;
    }

    /**
     * 使用给定程序执行计算（指代重写后复用；程序已生成，跳过 NL2Program）
     *
     * @param program   计算程序（由 rewriteProgram 产出）
     * @param evidences 检索证据（构建计算表格）
     * @return 计算结果
     */
    public CalcResult executeProgram(List<Map<String, Object>> program, List<SearchResult> evidences) {
        Map<String, String> tables = buildTables(evidences);
        if (tables.isEmpty()) {
            return CalcResult.failure("检索结果中无可用财务表格");
        }
        return execute(program, tables);
    }

    /**
     * 指代重写（模块06 调用）：将指代问题补全为完整程序
     *
     * @param question     指代问题（如"它的营业总收入是多少"）
     * @param previousProgram 最近 calc 历史条目的 program
     * @return 重写后的程序；失败返回 null（调用方降级 QA）
     */
    public List<Map<String, Object>> rewriteProgram(String question, List<Map<String, Object>> previousProgram) {
        if (previousProgram == null || previousProgram.isEmpty()) {
            return null;
        }
        try {
            String prevJson = objectMapper.writeValueAsString(previousProgram);
            List<Map<String, String>> messages = new ArrayList<>();
            messages.add(Map.of("role", "system",
                    "content", "你是财务计算程序重写器。用户有指代问题（如\"它的营业总收入\"），参考历史程序生成完整的新程序 JSON 数组。"
                            + "历史程序：" + prevJson + "。只输出 JSON 数组，不要解释。"));
            messages.add(Map.of("role", "user", "content", question));
            String content = deepSeekClient.complete(messages, 0.1);
            return parseProgram(content);
        } catch (Exception e) {
            logger.error("指代重写失败: {}", e.getMessage(), e);
            return null;
        }
    }

    // ------------------------------------------------------------------
    // 内部实现
    // ------------------------------------------------------------------

    /**
     * 从检索证据构建计算表格：key=表格名（headingPath 末级去序号），value=拼接的 Markdown
     */
    private Map<String, String> buildTables(List<SearchResult> evidences) {
        if (evidences == null || evidences.isEmpty()) {
            return Map.of();
        }
        // 同 (tableName) 收集多个 chunk，按 pageNo 排序拼接
        Map<String, List<SearchResult>> byTable = new LinkedHashMap<>();
        for (SearchResult r : evidences) {
            if (!"table".equalsIgnoreCase(r.getBlockType()) || r.getTableMarkdown() == null) {
                continue;
            }
            String tableName = deriveTableName(r.getHeadingPath());
            if (tableName.isEmpty()) {
                tableName = "table_" + r.getFileMd5().substring(0, 8) + "_" + r.getPageNo();
            }
            byTable.computeIfAbsent(tableName, k -> new ArrayList<>()).add(r);
        }

        Map<String, String> tables = new LinkedHashMap<>();
        for (Map.Entry<String, List<SearchResult>> e : byTable.entrySet()) {
            List<SearchResult> chunks = e.getValue();
            chunks.sort(Comparator.comparing(r -> r.getPageNo() == null ? 0 : r.getPageNo()));
            // 拼接：保留首个表头行，后续 chunk 跳过重复表头
            StringBuilder sb = new StringBuilder();
            String headerLine = null;
            for (SearchResult r : chunks) {
                String md = r.getTableMarkdown();
                if (md == null || md.isBlank()) {
                    continue;
                }
                List<String> lines = new ArrayList<>(md.lines().toList());
                if (lines.isEmpty()) {
                    continue;
                }
                if (headerLine == null && !lines.get(0).trim().startsWith("|---")) {
                    headerLine = lines.get(0);
                }
                for (String line : lines) {
                    // 跳过重复表头与分隔行
                    if (line.trim().startsWith("|---") || line.equals(headerLine)) {
                        continue;
                    }
                    sb.append(line).append("\n");
                }
            }
            if (headerLine != null) {
                tables.put(e.getKey(), headerLine + "\n|---|\n" + sb);
            }
        }
        return tables;
    }

    /**
     * 从 headingPath 推导表格名：末级标题去序号（"第十节 财务报告/合并利润表" → "合并利润表"）
     */
    private String deriveTableName(String headingPath) {
        if (headingPath == null || headingPath.isBlank()) {
            return "";
        }
        String last = headingPath.substring(headingPath.lastIndexOf('/') + 1);
        // 去序号前缀："1、" "（一）" "1.1" 等
        return last.replaceAll("^\\s*\\d+[、.．]\\s*", "")
                .replaceAll("^\\s*[（(][一二三四五六七八九十0-9]+[)）]\\s*", "")
                .trim();
    }

    /**
     * NL2Program：DeepSeek 生成结构化计算程序（含 few-shot）
     */
    private List<Map<String, Object>> generateProgram(String question, Set<String> tableNames) {
        try {
            List<Map<String, String>> messages = new ArrayList<>();
            messages.add(Map.of("role", "system", "content", buildProgramPrompt(tableNames)));
            // few-shot 示例
            messages.add(Map.of("role", "user", "content",
                    "2023年毛利率是多少？"));
            messages.add(Map.of("role", "assistant", "content",
                    "[{\"op\":\"lookup\",\"table\":\"利润表\",\"row\":\"营业总收入\",\"period\":\"2023\"},"
                            + "{\"op\":\"lookup\",\"table\":\"利润表\",\"row\":\"净利润\",\"period\":\"2023\"},"
                            + "{\"op\":\"div\",\"a\":2,\"b\":1}]"));
            messages.add(Map.of("role", "user", "content", question));

            String content = deepSeekClient.complete(messages, 0.1);
            return parseProgram(content);
        } catch (Exception e) {
            logger.error("NL2Program 生成失败: {}", e.getMessage(), e);
            return null;
        }
    }

    /**
     * 程序生成 system 指令（schema + op 白名单 + 可用表）
     */
    private String buildProgramPrompt(Set<String> tableNames) {
        return "你是财务计算程序生成器。根据用户问题生成结构化计算程序 JSON 数组。\n"
                + "可用操作(op)与参数：\n"
                + "- lookup: {\"op\":\"lookup\",\"table\":\"表名\",\"row\":\"指标行名\",\"period\":\"年份\"} 取单元格值\n"
                + "- div/mul/add/sub: {\"op\":\"div\",\"a\":1,\"b\":2}，a/b 引用前面步骤索引(从1开始)或数字\n"
                + "- compare: {\"op\":\"compare\",\"a\":1,\"b\":2,\"op\":\"gt|lt|eq\"}\n"
                + "- agg: {\"op\":\"agg\",\"table\":\"利润表\",\"row\":\"营业总收入\",\"periods\":[\"2021\",\"2022\",\"2023\"],\"func\":\"sum|avg|min|max\"}\n"
                + "- unit_convert: {\"op\":\"unit_convert\",\"a\":1,\"from\":\"万元\",\"to\":\"元\"}\n"
                + "可用表（只能使用以下表名，禁止编造）：" + String.join("、", tableNames) + "\n"
                + "注意：表格中的行名可能带缩进/序号（如\"1、营业总收入\"），lookup 的 row 用模糊匹配即可。\n"
                + "只输出 JSON 数组，不要任何解释文字。";
    }

    /**
     * 解析 LLM 输出的程序 JSON（兼容 ```json 代码块包裹）
     */
    private List<Map<String, Object>> parseProgram(String content) {
        if (content == null || content.isBlank()) {
            return null;
        }
        try {
            String json = content.trim();
            // 去掉 ```json ... ``` 包裹
            if (json.startsWith("```")) {
                json = json.replaceAll("^```(json)?\\s*", "").replaceAll("\\s*```$", "");
            }
            List<Map<String, Object>> program = objectMapper.readValue(json,
                    new TypeReference<List<Map<String, Object>>>() {
                    });
            // op 白名单校验
            for (Map<String, Object> step : program) {
                Object op = step.get("op");
                if (op == null || !ALLOWED_OPS.contains(op.toString())) {
                    logger.warn("程序含非法 op: {}", op);
                    return null;
                }
            }
            return program;
        } catch (Exception e) {
            logger.error("程序 JSON 解析失败: {}", e.getMessage());
            return null;
        }
    }

    /**
     * 调用 8801/calc 沙箱执行；传输失败重试 1 次，语义失败不重试
     */
    private CalcResult execute(List<Map<String, Object>> program, Map<String, String> tables) {
        Map<String, Object> body = Map.of("program", program, "tables", tables);
        int attempts = 2;
        for (int i = 0; i < attempts; i++) {
            try {
                String resp = pythonClient.post()
                        .uri("/calc")
                        .bodyValue(body)
                        .retrieve()
                        .bodyToMono(String.class)
                        .block(java.time.Duration.ofSeconds(60));
                return parseCalcResponse(resp);
            } catch (Exception e) {
                logger.warn("8801/calc 调用失败(第{}次): {}", i + 1, e.getMessage());
                if (i == attempts - 1) {
                    return CalcResult.failure("计算服务不可用: " + e.getMessage());
                }
            }
        }
        return CalcResult.failure("计算服务不可用");
    }

    /**
     * 解析 /calc 响应：{result, unit, process_steps:[{step,value,unit}], message}
     */
    private CalcResult parseCalcResponse(String resp) {
        try {
            JsonNode node = objectMapper.readTree(resp);
            String message = node.path("message").asText(null);
            if (message != null && !message.isBlank()) {
                // 语义失败（200 + message 非空）
                return CalcResult.failure(message);
            }
            Double value = node.path("result").isNull() ? null : node.path("result").asDouble();
            String unit = node.path("unit").asText("");
            List<CalcResult.Step> steps = new ArrayList<>();
            JsonNode stepsNode = node.path("process_steps");
            if (stepsNode.isArray()) {
                for (JsonNode s : stepsNode) {
                    steps.add(new CalcResult.Step(
                            s.path("step").asText(""),
                            s.path("value").isNull() ? null : s.path("value").asDouble(),
                            s.path("unit").asText("")));
                }
            }
            return CalcResult.success(value, unit, steps);
        } catch (Exception e) {
            logger.error("解析 /calc 响应失败: {}", e.getMessage(), e);
            return CalcResult.failure("计算响应解析失败");
        }
    }
}
