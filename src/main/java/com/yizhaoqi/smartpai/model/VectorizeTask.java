package com.yizhaoqi.smartpai.model;

import lombok.AllArgsConstructor;
import lombok.Data;
import lombok.NoArgsConstructor;

/**
 * 向量化任务（阶段5 平台层异步化）：解析完成后由 Producer 投递，
 * VectorizationConsumer 消费（分页拉 chunk → 限速 → 缓存 → embedding → ES bulk）。
 */
@Data
@AllArgsConstructor
@NoArgsConstructor
public class VectorizeTask {
    /** 文件 MD5（MySQL document_vectors 主键维度） */
    private String fileMd5;

    /** 上传用户ID */
    private String userId;

    /** 组织标签 */
    private String orgTag;

    /** 是否公开 */
    private boolean isPublic;

    /** 目标索引名（null=IndexRouter 当前路由；A/B 评测可指定 knowledge_base_v2 等） */
    private String indexName;
}
