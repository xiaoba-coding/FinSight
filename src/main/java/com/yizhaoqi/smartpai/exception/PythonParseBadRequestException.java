package com.yizhaoqi.smartpai.exception;

/**
 * Python解析服务业务错误（400/413，不可重试）
 *
 * 例如：PARSE_UNSUPPORTED / PDF_ENCRYPTED / TABLE_PARSE_FAILED / RESPONSE_TOO_LARGE。
 * 处理策略：透传 error_code，在 Kafka 层通过
 * {@code addNotRetryableExceptions} 注册为不可重试，直接进入死信队列 file-processing-dlt。
 */
public class PythonParseBadRequestException extends RuntimeException {

    /** 上游返回的错误码 */
    private final String errorCode;

    public PythonParseBadRequestException(String errorCode, String message) {
        super(message);
        this.errorCode = errorCode;
    }

    public String getErrorCode() {
        return errorCode;
    }
}
