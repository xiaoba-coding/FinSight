package com.yizhaoqi.smartpai.service.calc;

import com.yizhaoqi.smartpai.entity.SearchResult;

import java.util.List;

/**
 * 计算请求（模块05）
 *
 * @param question  用户原始问题（如"2023年毛利率较2022年变化多少"）
 * @param evidences 检索到的证据片段（含 tableMarkdown/headingPath，用于构建计算表格）
 */
public record CalcRequest(String question, List<SearchResult> evidences) {
}
