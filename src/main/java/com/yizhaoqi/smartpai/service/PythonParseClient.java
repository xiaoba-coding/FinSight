package com.yizhaoqi.smartpai.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.yizhaoqi.smartpai.exception.ParseContractException;
import com.yizhaoqi.smartpai.exception.PythonParseBadRequestException;
import com.yizhaoqi.smartpai.exception.PythonParseException;
import com.yizhaoqi.smartpai.model.ParseResult;
import io.netty.channel.ChannelOption;
import io.netty.handler.timeout.ReadTimeoutHandler;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.client.reactive.ReactorClientHttpConnector;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.client.WebClientRequestException;
import org.springframework.web.reactive.function.client.WebClientResponseException;
import reactor.netty.http.client.HttpClient;
import reactor.util.retry.Retry;

import java.time.Duration;
import java.util.Map;
import java.util.concurrent.TimeoutException;

/**
 * Python 解析服务客户端
 *
 * 调用 8801 /parse 将 PDF 解析为结构化块（paragraph/table/header/footer）。
 * 异常分族（错误码透传）：
 * - 5xx / 超时 / 连接失败 → PythonParseException（可重试，重试后仍失败由 ParseService 降级 Tika）；
 * - 400 / 413 → PythonParseBadRequestException（不可重试，直达 Kafka 死信）；
 * - 契约违背（docId≠fileMd5 或 version≠"1.0"）→ ParseContractException（致命，不降级）。
 */
@Component
public class PythonParseClient {

    private static final Logger logger = LoggerFactory.getLogger(PythonParseClient.class);

    private final WebClient webClient;
    private final ObjectMapper objectMapper;
    private final int retry;

    /**
     * @param baseUrl       Python 服务地址（finsight.python-parse.base-url）
     * @param connectTimeout 连接超时（毫秒，统一 5000）
     * @param readTimeout    读取超时（毫秒，180000）
     * @param retry          仅 5xx/超时类的重试次数（默认 1）
     */
    public PythonParseClient(
            @Value("${finsight.python-parse.base-url}") String baseUrl,
            @Value("${finsight.python-parse.connect-timeout:5000}") int connectTimeout,
            @Value("${finsight.python-parse.read-timeout:180000}") int readTimeout,
            @Value("${finsight.python-parse.retry:1}") int retry) {
        this.retry = retry;
        this.objectMapper = new ObjectMapper();

        // 显式配置连接/读取超时，避免 WebClient 默认无超时导致线程挂死
        HttpClient httpClient = HttpClient.create()
                .option(ChannelOption.CONNECT_TIMEOUT_MILLIS, connectTimeout)
                .responseTimeout(Duration.ofMillis(readTimeout))
                .doOnConnected(conn -> conn.addHandlerLast(
                        new ReadTimeoutHandler(readTimeout, java.util.concurrent.TimeUnit.MILLISECONDS)));

        this.webClient = WebClient.builder()
                .baseUrl(baseUrl)
                .clientConnector(new ReactorClientHttpConnector(httpClient))
                // 年报解析 JSON 可达数十MB（166页/8000+块），默认 256KB 缓冲会截断响应
                .codecs(configurer -> configurer.defaultCodecs().maxInMemorySize(64 * 1024 * 1024))
                .build();
    }

    /**
     * 调用 /parse 解析 PDF
     *
     * @param fileMd5  文件 MD5（用于契约校验 docId）
     * @param filePath 本地文件绝对路径（须位于 allowed-base-dir 白名单内）
     * @return 解析结果（已通过契约校验）
     */
    public ParseResult parsePdf(String fileMd5, String filePath) {
        Map<String, Object> requestBody = Map.of("filePath", filePath);

        try {
            logger.info("调用Python解析服务 /parse，fileMd5: {}, filePath: {}", fileMd5, filePath);

            ParseResult result = webClient.post()
                    .uri("/parse")
                    .bodyValue(requestBody)
                    .retrieve()
                    .bodyToMono(ParseResult.class)
                    .retryWhen(Retry.fixedDelay(retry, Duration.ofSeconds(1))
                            .filter(this::isRetryable))
                    .block(Duration.ofMillis(180_000));

            // 契约校验：docId 必须等于 fileMd5，version 必须为 1.0（契约单源，防漂移）
            if (result == null) {
                throw new ParseContractException("解析服务返回空响应，fileMd5: " + fileMd5);
            }
            if (!fileMd5.equals(result.getDocId())) {
                throw new ParseContractException(
                        "解析契约违背：docId(" + result.getDocId() + ") != fileMd5(" + fileMd5 + ")");
            }
            if (!"1.0".equals(result.getVersion())) {
                throw new ParseContractException(
                        "解析契约违背：version(" + result.getVersion() + ") != 1.0");
            }

            logger.info("解析完成，fileMd5: {}, blocks: {}, scanned: {}",
                    fileMd5, result.getBlocks() == null ? 0 : result.getBlocks().size(), result.getScanned());
            return result;
        } catch (WebClientResponseException e) {
            // 4xx：业务错误不可重试，透传 error_code 直达死信
            if (e.getStatusCode().is4xxClientError()) {
                String errorCode = extractErrorCode(e.getResponseBodyAsString());
                logger.error("解析服务返回业务错误，fileMd5: {}, status: {}, error_code: {}",
                        fileMd5, e.getStatusCode(), errorCode);
                throw new PythonParseBadRequestException(errorCode, "解析服务错误: " + e.getMessage());
            }
            // 5xx：可重试（retryWhen 已处理），重试耗尽后转可降级异常
            logger.error("解析服务 5xx 错误，fileMd5: {}, status: {}", fileMd5, e.getStatusCode());
            throw new PythonParseException("解析服务 5xx 错误: " + e.getMessage(), e);
        } catch (WebClientRequestException | IllegalStateException e) {
            // 连接失败 / 读取超时：可重试后降级
            logger.error("解析服务调用失败（连接/超时），fileMd5: {}", fileMd5, e);
            throw new PythonParseException("解析服务调用失败: " + e.getMessage(), e);
        }
    }

    /**
     * 判断是否为可重试异常（仅 5xx 与传输层异常，400 不重试）
     */
    private boolean isRetryable(Throwable throwable) {
        if (throwable instanceof WebClientResponseException e) {
            return e.getStatusCode().is5xxServerError();
        }
        return throwable instanceof WebClientRequestException
                || throwable instanceof TimeoutException
                || throwable instanceof IllegalStateException;
    }

    /**
     * 从 4xx 错误响应体中提取 error_code（格式 {"error_code":"...","message":"..."}）
     */
    private String extractErrorCode(String responseBody) {
        try {
            JsonNode node = objectMapper.readTree(responseBody);
            JsonNode code = node.get("error_code");
            return code != null ? code.asText() : HttpStatus.BAD_REQUEST.getReasonPhrase();
        } catch (Exception e) {
            return HttpStatus.BAD_REQUEST.getReasonPhrase();
        }
    }
}
