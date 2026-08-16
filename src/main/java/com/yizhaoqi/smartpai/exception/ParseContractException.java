package com.yizhaoqi.smartpai.exception;

/**
 * 解析契约违背异常（致命，不降级）
 *
 * 触发场景：
 * - 解析响应 docId 与请求 fileMd5 不一致；
 * - 解析响应 version 不是 "1.0"。
 *
 * 契约违背说明 Python 端与 Java 端契约漂移，属系统级缺陷，
 * 不允许 Tika 降级掩盖，直接进入 Kafka 死信并告警。
 */
public class ParseContractException extends RuntimeException {

    public ParseContractException(String message) {
        super(message);
    }

    public ParseContractException(String message, Throwable cause) {
        super(message, cause);
    }
}
