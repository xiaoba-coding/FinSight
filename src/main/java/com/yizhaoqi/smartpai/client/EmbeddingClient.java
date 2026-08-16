package com.yizhaoqi.smartpai.client;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.client.WebClientResponseException;
import reactor.util.retry.Retry;

import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

/**
 * 嵌入向量生成客户端（模块03，FinSight 限流友好重构）
 *
 * 设计要点（应对 DashScope 限流 429）：
 * 1. **批次级指数退避**：单批请求遇 429/5xx 时按 2^N 秒退避重试（2s/4s/8s/16s/32s），
 *    上限 retry 次（默认 5），大幅降低限流导致的整体失败；
 * 2. **并发可配置**：finsight.embedding.concurrency（默认 2），与 DashScope RPM 配额匹配；
 * 3. **批次失败隔离**：单个批次重试耗尽失败不影响其他批次（记录失败数），
 *    失败批次超过阈值才整体失败（由调用方决定重跑），避免"一个批次失败全部重来"。
 */
@Component
public class EmbeddingClient {

    @Value("${embedding.api.model}")
    private String modelId;

    @Value("${embedding.api.batch-size:100}")
    private int batchSize;

    @Value("${embedding.api.dimension:2048}")
    private int dimension;

    /** embedding 并发数（finsight.embedding.concurrency，默认 2 防限流） */
    @Value("${finsight.embedding.concurrency:2}")
    private int concurrency;

    /** 单批最大重试次数（429/5xx 指数退避） */
    @Value("${finsight.embedding.retry:5}")
    private int retry;

    /** 失败批次占比阈值：超过则整体失败（否则跳过失败批次） */
    @Value("${finsight.embedding.max-failure-ratio:0.1}")
    private double maxFailureRatio;

    /** 查询侧指令前缀（阶段2：bge-m3/Qwen3 检索指令；默认空=不发，保持与 A/B 评测口径一致） */
    @Value("${finsight.embedding.query-prefix:}")
    private String queryPrefix;

    private static final Logger logger = LoggerFactory.getLogger(EmbeddingClient.class);
    private final WebClient webClient;
    private final ObjectMapper objectMapper;

    public EmbeddingClient(WebClient embeddingWebClient, ObjectMapper objectMapper) {
        this.webClient = embeddingWebClient;
        this.objectMapper = objectMapper;
    }

    /**
     * 调用通义千问 API 生成向量（批次并发 + 指数退避 + 失败隔离）
     *
     * @param texts 输入文本列表
     * @return 对应的向量列表（保持输入顺序；失败批次对应的位置为 null）
     * @throws RuntimeException 失败批次占比超过阈值
     */
    public List<float[]> embed(List<String> texts) {
        return embed(texts, false);
    }

    /**
     * 生成向量（isQuery 区分文档/查询侧，查询侧可加检索指令前缀）
     *
     * @param texts  输入文本列表
     * @param isQuery true=查询侧（加指令前缀，若配置）；false=文档侧
     * @return 对应的向量列表（保持输入顺序；失败批次对应的位置为 null）
     */
    public List<float[]> embed(List<String> texts, boolean isQuery) {
        logger.info("开始生成向量，文本数量: {}, batchSize: {}, concurrency: {}, isQuery: {}",
                texts.size(), batchSize, concurrency, isQuery);
        List<String> payload = texts;
        if (isQuery && queryPrefix != null && !queryPrefix.isBlank()) {
            payload = texts.stream().map(t -> queryPrefix + t).toList();
            logger.debug("查询侧应用指令前缀: {}", queryPrefix);
        }

        // 1. 按 batchSize 切批
        List<List<String>> batches = new ArrayList<>();
        for (int start = 0; start < texts.size(); start += batchSize) {
            batches.add(texts.subList(start, Math.min(start + batchSize, texts.size())));
        }

        // 2. 并发执行批次（每批独立重试，失败隔离）
        ExecutorService executor = Executors.newFixedThreadPool(Math.min(concurrency, batches.size()));
        List<float[]> result = new ArrayList<>(texts.size());
        int failedBatches = 0;
        try {
            List<Future<BatchResult>> futures = batches.stream()
                    .map(batch -> executor.submit(() -> callBatchWithRetry(batch)))
                    .toList();

            // 3. 按批次顺序收集（保持输入顺序）
            for (Future<BatchResult> future : futures) {
                BatchResult br = future.get();
                if (br.vectors() != null) {
                    result.addAll(br.vectors());
                } else {
                    failedBatches++;
                    logger.warn("批次失败（重试耗尽），跳过该批次 {} 条", br.size());
                    for (int i = 0; i < br.size(); i++) {
                        result.add(null); // 占位，保持顺序
                    }
                }
            }
        } catch (Exception e) {
            logger.error("向量化执行异常: {}", e.getMessage(), e);
            throw new RuntimeException("向量生成失败", e);
        } finally {
            executor.shutdown();
            try {
                executor.awaitTermination(10, TimeUnit.SECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }

        // 4. 失败占比超阈值 → 整体失败（调用方重跑该文件；否则跳过失败批次部分成功）
        double failureRatio = batches.isEmpty() ? 0 : (double) failedBatches / batches.size();
        if (failureRatio > maxFailureRatio) {
            logger.error("向量化失败批次占比 {:.2f} 超过阈值 {:.2f}，整体失败", failureRatio, maxFailureRatio);
            throw new RuntimeException("向量化失败批次过多(" + failedBatches + "/" + batches.size() + ")");
        }
        if (failedBatches > 0) {
            logger.warn("向量化部分失败，{} 个批次跳过（占 {:.2f}），其余成功", failedBatches, failureRatio);
        } else {
            logger.info("成功生成向量，总数量: {}", result.size());
        }
        return result;
    }

    /** 批次调用结果 */
    private record BatchResult(List<float[]> vectors, int size) {
    }

    /**
     * 单批调用 + 指数退避重试（429/5xx 时按 2^N 秒退避）
     */
    private BatchResult callBatchWithRetry(List<String> batch) {
        long baseDelayMs = 2000;
        for (int attempt = 0; ; attempt++) {
            try {
                String response = callApiOnce(batch);
                return new BatchResult(parseVectors(response), batch.size());
            } catch (WebClientResponseException e) {
                boolean retryable = e.getStatusCode() == HttpStatus.TOO_MANY_REQUESTS
                        || e.getStatusCode().is5xxServerError();
                if (retryable && attempt < retry) {
                    long delayMs = baseDelayMs * (1L << attempt); // 2s,4s,8s,16s,32s
                    logger.warn("embedding 批次限流/5xx({}), 第 {} 次退避重试，等待 {}ms",
                            e.getStatusCode(), attempt + 1, delayMs);
                    try {
                        Thread.sleep(delayMs);
                    } catch (InterruptedException ie) {
                        Thread.currentThread().interrupt();
                        return new BatchResult(null, batch.size());
                    }
                    continue;
                }
                logger.error("embedding 批次最终失败: {}", e.getStatusCode());
                return new BatchResult(null, batch.size());
            } catch (Exception e) {
                // 网络层失败（连接/超时）：也退避重试
                if (attempt < retry) {
                    long delayMs = baseDelayMs * (1L << attempt);
                    logger.warn("embedding 网络失败({}), 第 {} 次退避重试，等待 {}ms",
                            e.getMessage(), attempt + 1, delayMs);
                    try {
                        Thread.sleep(delayMs);
                    } catch (InterruptedException ie) {
                        Thread.currentThread().interrupt();
                        return new BatchResult(null, batch.size());
                    }
                    continue;
                }
                logger.error("embedding 批次最终失败: {}", e.getMessage());
                return new BatchResult(null, batch.size());
            }
        }
    }

    private String callApiOnce(List<String> batch) {
        Map<String, Object> requestBody = new HashMap<>();
        requestBody.put("model", modelId);
        requestBody.put("input", batch);
        // 阶段2：本地 TEI 默认输出模型固定维度，不发 dimension 参数（DashScope 兼容模式亦接受缺省）
        requestBody.put("encoding_format", "float");

        return webClient.post()
                .uri("/embeddings")
                .bodyValue(requestBody)
                .retrieve()
                .bodyToMono(String.class)
                .block(Duration.ofSeconds(60));
    }

    private List<float[]> parseVectors(String response) throws Exception {
        JsonNode jsonNode = objectMapper.readTree(response);
        JsonNode data = jsonNode.get("data");
        if (data == null || !data.isArray()) {
            throw new RuntimeException("API 响应格式错误: data 字段不存在或不是数组");
        }

        List<float[]> vectors = new ArrayList<>();
        for (JsonNode item : data) {
            JsonNode embedding = item.get("embedding");
            if (embedding != null && embedding.isArray()) {
                float[] vector = new float[embedding.size()];
                for (int i = 0; i < embedding.size(); i++) {
                    vector[i] = (float) embedding.get(i).asDouble();
                }
                // 阶段2：KNN 向量长度与配置维度强校验（不一致快速失败，避免 ES 维度错误后知后觉）
                if (dimension > 0 && vector.length != dimension) {
                    throw new RuntimeException("向量维度不匹配: 期望 " + dimension + ", 实际 " + vector.length
                            + "（检查 embedding.api.model / dimension 配置与索引 dims）");
                }
                vectors.add(vector);
            }
        }
        return vectors;
    }
}
