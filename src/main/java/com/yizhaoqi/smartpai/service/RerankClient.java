package com.yizhaoqi.smartpai.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.yizhaoqi.smartpai.entity.SearchResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/**
 * Rerank 重排客户端（模块04）
 *
 * 调用 Python 微服务 8801 /rerank（Qwen3-Reranker 交叉编码器，见 python/parse-service/app/services/rerank_service.py）。
 * 调用失败（服务不可用/超时）返回 null，由调用方（HybridSearchService）降级为规则分排序，
 * 保证检索链路永不因 rerank 不可用而中断。
 */
@Component
public class RerankClient {

    private static final Logger logger = LoggerFactory.getLogger(RerankClient.class);

    private final WebClient webClient;
    private final ObjectMapper objectMapper;

    public RerankClient(@Value("${finsight.python-parse.base-url}") String baseUrl,
                        @Value("${finsight.python-parse.connect-timeout:5000}") int connectTimeout) {
        this.objectMapper = new ObjectMapper();
        this.webClient = WebClient.builder()
                .baseUrl(baseUrl)
                .codecs(cfg -> cfg.defaultCodecs().maxInMemorySize(8 * 1024 * 1024))
                .build();
    }

    /**
     * 对候选文档执行交叉编码器精排
     *
     * @param query 用户查询
     * @param docs  候选文档（text 为参与精排的文本：table 块取 tableMarkdown，正文取 textContent）
     * @return 精排分数列表（与 docs 顺序一一对应，0-1）；失败返回 null（调用方降级）
     */
    public List<Double> rerank(String query, List<SearchResult> docs) {
        if (docs == null || docs.isEmpty()) {
            return List.of();
        }
        try {
            // 构造请求体：docs 数组带 index 与 text
            List<Map<String, Object>> docList = new ArrayList<>(docs.size());
            for (int i = 0; i < docs.size(); i++) {
                SearchResult r = docs.get(i);
                String text = "table".equalsIgnoreCase(r.getBlockType()) && r.getTableMarkdown() != null
                        ? r.getTableMarkdown()
                        : r.getTextContent();
                docList.add(Map.of("index", i, "text", text == null ? "" : text));
            }
            Map<String, Object> body = Map.of("query", query, "docs", docList);

            String resp = webClient.post()
                    .uri("/rerank")
                    .bodyValue(body)
                    .retrieve()
                    .bodyToMono(String.class)
                    .timeout(java.time.Duration.ofSeconds(30))
                    .block();

            // 解析响应 [{"index":0,"score":0.87}, ...]，按 index 映射回顺序
            JsonNode root = objectMapper.readTree(resp);
            Double[] scores = new Double[docs.size()];
            if (root.isArray()) {
                for (JsonNode item : root) {
                    int idx = item.path("index").asInt(-1);
                    double sc = item.path("score").asDouble(0.0);
                    if (idx >= 0 && idx < scores.length) {
                        scores[idx] = sc;
                    }
                }
            }
            List<Double> result = new ArrayList<>(docs.size());
            for (Double s : scores) {
                result.add(s == null ? 0.0 : s);
            }
            return result;
        } catch (Exception e) {
            logger.warn("Rerank 调用失败，降级为规则分排序: {}", e.getMessage());
            return null;
        }
    }
}
