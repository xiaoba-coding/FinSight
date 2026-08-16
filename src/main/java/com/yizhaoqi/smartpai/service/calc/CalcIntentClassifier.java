package com.yizhaoqi.smartpai.service.calc;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.Arrays;
import java.util.List;
import java.util.regex.Pattern;

/**
 * 计算意图分类器（模块05）
 *
 * 规则判定：问题含确定性计算信号（财务指标词 + 运算意图）→ CALC，否则 QA。
 * 指标词表（可扩展）：毛利率/ROE/资产负债率/同比增长/同比/合计/净额/计算/除以/减去/变化等。
 *
 * 主控裁决 #3：ChatHandler 全链路仅调用一次 classify（分类次数恒 1）。
 */
@Component
public class CalcIntentClassifier {

    private static final Logger logger = LoggerFactory.getLogger(CalcIntentClassifier.class);

    /** 确定性计算信号词（命中任一即倾向 CALC） */
    private static final List<String> CALC_TRIGGER_WORDS = List.of(
            "毛利率", "净利率", "ROE", "净资产收益率", "资产负债率", "每股收益", "EPS",
            "同比增长", "同比下降", "同比", "环比", "增长率", "增幅", "增速",
            "占比", "比例", "倍数", "合计", "总和", "净额", "差额", "差值",
            "计算", "除以", "减去", "加上", "乘以", "除", "减", "加",
            "增长了多少", "下降了多少", "变化多少", "变动", "翻了几倍",
            "gross margin", "net margin", "ratio", "year-over-year", "yoy");

    /** 财务指标词（含"是多少/多少"等数值问询时走 CALC，如"营业总收入是多少"） */
    private static final List<String> METRIC_QUERY_WORDS = List.of(
            "营业总收入", "营业收入", "营业总成本", "营业成本", "净利润", "归母净利润",
            "归属于母公司", "利润总额", "总资产", "净资产", "货币资金", "应收账款",
            "存货", "每股收益", "经营活动产生的现金流量", "现金流量净额",
            "revenue", "income", "earnings", "assets", "liability");

    /** 数值运算信号：问题含数字与单位词 */
    private static final Pattern NUMERIC_OP_PATTERN = Pattern.compile(
            "\\d+(年|年度)?|多少|几倍|百分之|%|万元|亿元|万元|百万|billion|million");

    /**
     * 分类：确定性计算 or 普通问答
     *
     * @param question 用户问题
     * @return CalcIntent.CALC 或 QA
     */
    public CalcIntent classify(String question) {
        if (question == null || question.isBlank()) {
            return CalcIntent.QA;
        }
        String q = question.toLowerCase();
        for (String word : CALC_TRIGGER_WORDS) {
            if (q.contains(word.toLowerCase())) {
                logger.debug("问题命中计算信号词[{}]，分类为 CALC", word);
                return CalcIntent.CALC;
            }
        }
        // 财务指标词 + 数值问询（"多少/数字/率"）→ CALC（如"营业总收入是多少"）
        boolean hasMetric = METRIC_QUERY_WORDS.stream().anyMatch(w -> q.contains(w.toLowerCase()));
        boolean hasNumericAsk = NUMERIC_OP_PATTERN.matcher(q).find()
                && (q.contains("多少") || q.contains("是") || q.contains("如何")
                    || q.contains("率") || q.contains("对比") || q.contains("变化"));
        if (hasMetric && hasNumericAsk) {
            logger.debug("问题含财务指标词与数值问询，分类为 CALC");
            return CalcIntent.CALC;
        }
        // 数值运算意图兜底（含年份+运算词）
        if (NUMERIC_OP_PATTERN.matcher(q).find()
                && (q.contains("率") || q.contains("增长") || q.contains("下降")
                    || q.contains("合计") || q.contains("占比") || q.contains("对比"))) {
            logger.debug("问题含数值运算意图，分类为 CALC");
            return CalcIntent.CALC;
        }
        return CalcIntent.QA;
    }
}
