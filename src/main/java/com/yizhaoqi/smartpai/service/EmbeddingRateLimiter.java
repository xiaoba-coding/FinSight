package com.yizhaoqi.smartpai.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * Embedding 令牌桶限速器（阶段5 平台层，JDK 自研平滑令牌桶，无第三方依赖）
 *
 * 语义从"匹配 DashScope RPM"改为"匹配本地推理实测吞吐"：
 * rate = 实测吞吐×0.8（设计稿 §5.5），burst = 2×，避免打爆本地 TEI 服务端。
 * 单 JVM 单调用方，synchronized 足够。
 * `finsight.embedding.rate-limit.enabled=false` 关闭（回退现状直跑）。
 */
@Component
public class EmbeddingRateLimiter {

    private static final Logger logger = LoggerFactory.getLogger(EmbeddingRateLimiter.class);

    /** 是否启用限速 */
    @Value("${finsight.embedding.rate-limit.enabled:false}")
    private boolean enabled;

    /** 令牌速率：条/分钟（= 实测吞吐×0.8；默认 800 条/分钟） */
    @Value("${finsight.embedding.rate-limit.permits-per-minute:800}")
    private double permitsPerMinute;

    /** 桶容量（burst）：2× 每分钟速率 */
    private volatile double maxTokens;

    private double tokens;
    private long lastRefillNanos = System.nanoTime();
    private volatile boolean initialized = false;

    private void ensureInit() {
        if (!initialized) {
            synchronized (this) {
                if (!initialized) {
                    maxTokens = permitsPerMinute * 2;
                    tokens = maxTokens; // 初始满桶
                    initialized = true;
                    logger.info("Embedding 限速初始化: {} 条/分钟（burst={}）", permitsPerMinute, maxTokens);
                }
            }
        }
    }

    /** 按时间平滑补充令牌 */
    private void refill() {
        long now = System.nanoTime();
        double elapsedMin = (now - lastRefillNanos) / 60_000_000_000.0;
        lastRefillNanos = now;
        tokens = Math.min(maxTokens, tokens + elapsedMin * permitsPerMinute);
    }

    /**
     * 获取 n 个令牌（阻塞直至可用）；未启用时立即返回
     */
    public void acquire(int n) {
        if (!enabled) {
            return;
        }
        ensureInit();
        int need = Math.max(1, n);
        synchronized (this) {
            refill();
            if (tokens < need) {
                // 等待补充到足够（最多等 need/rate 分钟）
                double waitMin = (need - tokens) / permitsPerMinute;
                long waitNanos = (long) (waitMin * 60_000_000_000.0);
                logger.debug("令牌不足，等待 {:.1f}s（需要 {} 个）", waitNanos / 1e9, need);
                try {
                    Thread.sleep(waitNanos / 1_000_000, (int) (waitNanos % 1_000_000));
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                }
                refill();
            }
            tokens -= need;
        }
    }

    /** 动态调整速率（实测校准后单点调用） */
    public synchronized void reconfigure(double permitsPerMinute) {
        this.permitsPerMinute = permitsPerMinute;
        this.maxTokens = permitsPerMinute * 2;
        this.tokens = Math.min(this.tokens, maxTokens);
        this.initialized = true;
        logger.info("Embedding 限速调整为 {} 条/分钟", permitsPerMinute);
    }
}
