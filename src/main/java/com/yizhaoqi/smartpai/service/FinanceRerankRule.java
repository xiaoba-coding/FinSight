package com.yizhaoqi.smartpai.service;

import com.yizhaoqi.smartpai.entity.SearchResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 财务领域规则粗排器（模块04）
 *
 * 在双路召回并集之后、交叉编码器精排之前，用财务领域规则为候选加分：
 * 1. 表格完整性：blockType=table 且 tableMarkdown 含表头+数据（+5）；
 * 2. 指标名对齐：query 中的财务指标词（营业收入/净利润/毛利率/ROE 等）命中表头或标题路径（+5）；
 * 3. 跨期覆盖：文本或标题路径中出现 ≥2 个不同年份（20\d{2}）（+3）；
 * 4. 块类型权重：table 块基础权重高于 paragraph（+1）。
 *
 * 规则分与双路分融合为最终 score（规则分 0-1 归一化后与 max(knn,bm25) 加权）。
 */
@Component
public class FinanceRerankRule {

    private static final Logger logger = LoggerFactory.getLogger(FinanceRerankRule.class);

    /** 年份模式：20xx */
    private static final Pattern YEAR_PATTERN = Pattern.compile("20\\d{2}");

    /** 常见财务指标词（命中 query 或表头） */
    private static final String[] METRIC_KEYWORDS = {
            "营业收入", "营业总收入", "净利润", "归母净利润", "归属于母公司", "毛利率", "净利率",
            "ROE", "净资产收益率", "资产负债率", "总资产", "净资产", "每股收益", "EPS",
            "经营性现金流", "应收账款", "存货", "营业成本", "销售费用", "管理费用", "财务费用",
            "revenue", "income", "net income", "gross margin", "earnings", "asset", "liability", "equity"
    };

    /**
     * 计算规则加分（0-10 区间，供归一化）
     *
     * @param result 候选结果
     * @param query  用户查询
     * @return 规则分（0-10）
     */
    public double ruleScore(SearchResult result, String query) {
        double score = 0.0;

        // 1. 表格完整性：table 块且 tableMarkdown 含表头与数据行（| 分隔 ≥3 行）
        if ("table".equalsIgnoreCase(result.getBlockType())) {
            score += 1.0; // 块类型基础权重
            String md = result.getTableMarkdown();
            if (md != null) {
                long pipeLines = md.lines().filter(l -> l.trim().startsWith("|")).count();
                if (pipeLines >= 3) {
                    score += 4.0; // 完整表格（表头+数据）加分
                }
            }
        }

        // 2. 指标名对齐：query 指标词命中表头/标题路径
        String headingPath = result.getHeadingPath() == null ? "" : result.getHeadingPath();
        String tableMd = result.getTableMarkdown() == null ? "" : result.getTableMarkdown();
        String searchable = headingPath + " " + tableMd;
        for (String kw : METRIC_KEYWORDS) {
            if (query.contains(kw) && (searchable.contains(kw))) {
                score += 5.0;
                break;
            }
        }

        // 3. 跨期覆盖：文本/标题中出现 ≥2 个不同年份
        Matcher m = YEAR_PATTERN.matcher((headingPath + " " + result.getTextContent() == null ? "" : result.getTextContent()));
        java.util.Set<String> years = new java.util.HashSet<>();
        while (m.find()) {
            years.add(m.group());
        }
        if (years.size() >= 2) {
            score += 3.0;
        }

        return Math.min(score, 10.0);
    }

    /**
     * 融合双路分与规则分（归一化到 0-1）
     *
     * @param result  候选结果（knnScore/bm25Score 已填）
     * @param query   用户查询
     * @return 融合分（0-1）
     */
    public double fusedScore(SearchResult result, String query) {
        double dual = Math.max(
                result.getKnnScore() == null ? 0.0 : result.getKnnScore(),
                result.getBm25Score() == null ? 0.0 : result.getBm25Score());
        double rule = ruleScore(result, query) / 10.0;
        // 双路分占 70%，规则分占 30%（规则为辅助信号）
        return 0.7 * dual + 0.3 * rule;
    }

    /**
     * 提取 query 中的财务指标词（hitTerms，供前端高亮与评测）
     */
    public List<String> extractMetricTerms(String query) {
        java.util.List<String> terms = new java.util.ArrayList<>();
        for (String kw : METRIC_KEYWORDS) {
            if (query.toLowerCase().contains(kw.toLowerCase())) {
                terms.add(kw);
            }
        }
        // 年份词
        Matcher m = YEAR_PATTERN.matcher(query);
        while (m.find()) {
            terms.add(m.group());
        }
        return terms;
    }
}
