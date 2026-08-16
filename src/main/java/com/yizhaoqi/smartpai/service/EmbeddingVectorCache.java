package com.yizhaoqi.smartpai.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.stereotype.Component;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.security.MessageDigest;
import java.time.Duration;

/**
 * Embedding 文本级向量缓存（阶段6 缓存层）
 *
 * - key：`emb:{modelVersion}:{md5(embeddingText)}`，文本级而非文件级 → 跨文件复用
 *   boilerplate / GT 表格文本；版本键隔离模型升级（换模型即天然换 key 空间）。
 * - value：float32 原始字节（ByteArrayRedisSerializer，免 Base64 膨胀；1024 维 ≈ 4KB/条）。
 * - 与 deleteByFileMd5 文档级幂等正交：删文档不清缓存，仅模型升级清版本键。
 * - Redis 异常一律降级"未命中"直接计算（缓存不可用不阻塞向量化）。
 * - `finsight.embedding.cache.enabled=false` 一键回退现状。
 */
@Component
public class EmbeddingVectorCache {

    private static final Logger logger = LoggerFactory.getLogger(EmbeddingVectorCache.class);

    @Value("${finsight.embedding.cache.enabled:true}")
    private boolean enabled;

    @Value("${finsight.embedding.cache.ttl-days:30}")
    private long ttlDays;

    private final RedisTemplate<String, byte[]> byteArrayRedisTemplate;

    public EmbeddingVectorCache(RedisTemplate<String, byte[]> byteArrayRedisTemplate) {
        this.byteArrayRedisTemplate = byteArrayRedisTemplate;
    }

    /** 生成缓存 key：emb:{modelVersion}:{md5(embeddingText)} */
    public static String key(String modelVersion, String embeddingText) {
        String md5 = md5Hex(embeddingText);
        return "emb:" + modelVersion + ":" + md5;
    }

    /**
     * 读取缓存向量；未命中 / Redis 异常返回 null（降级直接计算）
     */
    public float[] get(String key) {
        if (!enabled) {
            return null;
        }
        try {
            byte[] raw = byteArrayRedisTemplate.opsForValue().get(key);
            if (raw == null) {
                return null;
            }
            if (raw.length % 4 != 0) {
                logger.warn("缓存向量字节长度异常 {}，视为未命中", raw.length);
                return null;
            }
            float[] vec = new float[raw.length / 4];
            ByteBuffer buf = ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN);
            buf.asFloatBuffer().get(vec);
            return vec;
        } catch (Exception e) {
            logger.warn("缓存读取失败（降级未命中）: {}", e.getMessage());
            return null;
        }
    }

    /**
     * 写入缓存（float32 小端字节）；Redis 异常静默降级（不影响主流程）
     */
    public void put(String key, float[] vector) {
        if (!enabled || vector == null) {
            return;
        }
        try {
            ByteBuffer buf = ByteBuffer.allocate(vector.length * 4).order(ByteOrder.LITTLE_ENDIAN);
            for (float v : vector) {
                buf.putFloat(v);
            }
            byteArrayRedisTemplate.opsForValue().set(key, buf.array(), Duration.ofDays(ttlDays));
        } catch (Exception e) {
            logger.warn("缓存写入失败（忽略）: {}", e.getMessage());
        }
    }

    private static String md5Hex(String text) {
        try {
            MessageDigest md = MessageDigest.getInstance("MD5");
            byte[] digest = md.digest(text.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(32);
            for (byte b : digest) {
                sb.append(String.format("%02x", b));
            }
            return sb.toString();
        } catch (Exception e) {
            throw new IllegalStateException("MD5 计算失败", e);
        }
    }
}
