package com.yizhaoqi.smartpai.exception;

/**
 * Python解析服务可重试异常（5xx/超时/响应过大等传输类错误）
 *
 * 处理策略（见 ParseService 主链路）：
 * 1. 重试 1 次（由 finsight.python-parse.retry 控制）；
 * 2. 仍失败则降级为 Tika 解析（tikaParseFallback），保证任务不丢。
 */
public class PythonParseException extends RuntimeException {

    public PythonParseException(String message) {
        super(message);
    }

    public PythonParseException(String message, Throwable cause) {
        super(message, cause);
    }
}
