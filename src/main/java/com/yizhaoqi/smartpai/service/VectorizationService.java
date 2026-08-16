package com.yizhaoqi.smartpai.service;

import com.yizhaoqi.smartpai.client.EmbeddingClient;
import com.yizhaoqi.smartpai.model.DocumentVector;
import com.yizhaoqi.smartpai.entity.EsDocument;
import com.yizhaoqi.smartpai.model.FileUpload;
import com.yizhaoqi.smartpai.repository.DocumentVectorRepository;
import com.yizhaoqi.smartpai.repository.FileUploadRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;

/**
 * 向量化服务（模块03，FinSight 改造；阶段5/6 平台层与缓存层集成）
 *
 * 流程：ChunkPageLoader 分页拉取 MySQL 分块 → 每页（缓存命中检查 → EmbeddingClient 分批生成向量
 * → 缓存写入）→ 构造 EsDocument（id=fileMd5:chunkId 确定性覆盖写）→ 先删后写（waitFor 刷新）
 * → bulkIndex 到目标索引。
 *
 * - 语义化嵌入：table 块以 tableMarkdown（含表头与数值）参与 embedding，提升表格召回；
 * - 缓存：文本级向量缓存（Redis，emb:{modelVersion}:{md5(text)}），同文本跨文件复用；
 * - 限速：EmbeddingRateLimiter（令牌桶，rate=实测×0.8），默认关闭回退现状；
 * - 幂等：deleteByFileMd5 + id 覆盖写，重跑即补传。
 */
@Service
public class VectorizationService {

    private static final Logger logger = LoggerFactory.getLogger(VectorizationService.class);

    /** 分页拉取页大小（阶段5） */
    private static final int PAGE_SIZE = 500;

    @Autowired
    private EmbeddingClient embeddingClient;

    @Autowired
    private ElasticsearchService elasticsearchService;

    @Autowired
    private DocumentVectorRepository documentVectorRepository;

    @Autowired
    private IndexRouter indexRouter;

    @Autowired
    private ChunkPageLoader chunkPageLoader;

    @Autowired
    private EmbeddingVectorCache embeddingVectorCache;

    @Autowired
    private EmbeddingRateLimiter embeddingRateLimiter;

    @Autowired
    private FileUploadRepository fileUploadRepository;

    /** 当前 embedding 模型名（写入 ES modelVersion，随配置切换：text-embedding-v4 / bge-m3 / qwen3） */
    @org.springframework.beans.factory.annotation.Value("${embedding.api.model}")
    private String modelVersion;

    /**
     * 执行向量化操作（将 fileMd5 的全部分块写入 ES 当前路由索引）
     *
     * @param fileMd5  文件指纹
     * @param userId   上传用户ID
     * @param orgTag   组织标签
     * @param isPublic 是否公开
     */
    public void vectorize(String fileMd5, String userId, String orgTag, boolean isPublic) {
        vectorize(fileMd5, userId, orgTag, isPublic, null);
    }

    /**
     * 执行向量化操作（indexName 指定目标索引；null 时用 IndexRouter.current()）
     *
     * @param fileMd5   文件指纹
     * @param userId    上传用户ID
     * @param orgTag    组织标签
     * @param isPublic  是否公开
     * @param indexName 目标索引名（A/B 评测指定如 knowledge_base_v2；null=路由索引）
     */
    public void vectorize(String fileMd5, String userId, String orgTag, boolean isPublic, String indexName) {
        try {
            String target = indexName != null && !indexName.isBlank() ? indexName : indexRouter.current();
            logger.info("开始向量化文件，fileMd5: {}, userId: {}, orgTag: {}, isPublic: {}, index: {}",
                    fileMd5, userId, orgTag, isPublic, target);

            long total = documentVectorRepository.countByFileMd5(fileMd5);
            if (total == 0) {
                logger.warn("未找到可向量化的分块内容，fileMd5: {}", fileMd5);
                return;
            }

            // 幂等：先删后写（waitFor 刷新，保证立即可查；按页 bulk 时 delete 只做一次）
            elasticsearchService.deleteByFileMd5(fileMd5, target, true);

            // 查文件名（写入 ES 供引用溯源直接使用；file_upload 无记录时（如评测数据）为 null）
            String fileName = fileUploadRepository.findByFileMd5(fileMd5)
                    .map(FileUpload::getFileName)
                    .orElse(null);

            // 分页处理：每页 缓存命中 → embed(miss) → 写缓存 → 构造 EsDocument → bulk
            int[] skipped = {0};
            chunkPageLoader.loadAll(fileMd5, PAGE_SIZE, pageChunks -> {
                List<EsDocument> docs = processPage(fileMd5, fileName, userId, orgTag, isPublic, pageChunks, skipped);
                if (!docs.isEmpty()) {
                    elasticsearchService.bulkIndex(docs, target);
                }
                return null;
            });

            if (skipped[0] > 0) {
                logger.warn("向量化跳过 {} 个失败批次 chunk（可重跑该文件补全），fileMd5: {}", skipped[0], fileMd5);
            }
            logger.info("向量化完成，fileMd5: {}, 分块总数: {}, 跳过: {}", fileMd5, total, skipped[0]);
        } catch (Exception e) {
            logger.error("向量化失败，fileMd5: {}", fileMd5, e);
            throw new RuntimeException("向量化失败", e);
        }
    }

    /**
     * 处理单页分块：缓存命中检查 → 未命中批量 embed → 写缓存 → 构造 ES 文档
     *
     * @return 构造好的 EsDocument 列表（跳过失败批次 null 向量）
     */
    private List<EsDocument> processPage(String fileMd5, String fileName, String userId, String orgTag, boolean isPublic,
                                         List<DocumentVector> chunks, int[] skipped) {
        List<String> texts = chunks.stream().map(this::embeddingText).toList();

        // 1. 缓存命中检查（文本级复用）
        List<float[]> vectors = new ArrayList<>(chunks.size());
        List<String> missTexts = new ArrayList<>();
        List<Integer> missIdx = new ArrayList<>();
        for (int i = 0; i < texts.size(); i++) {
            String text = texts.get(i);
            float[] cached = embeddingVectorCache.get(EmbeddingVectorCache.key(modelVersion, text));
            if (cached != null) {
                vectors.add(cached);
            } else {
                vectors.add(null); // 占位
                missTexts.add(text);
                missIdx.add(i);
            }
        }

        // 2. 未命中批量 embedding（内部 batch 并发 + 退避 + 失败隔离）
        if (!missTexts.isEmpty()) {
            embeddingRateLimiter.acquire(missTexts.size()); // 令牌桶限速（默认关闭）
            List<float[]> missVecs = embeddingClient.embed(missTexts);
            for (int j = 0; j < missIdx.size(); j++) {
                float[] vec = missVecs.get(j);
                vectors.set(missIdx.get(j), vec);
                if (vec != null) {
                    // 3. 写缓存（文本级；失败静默）
                    embeddingVectorCache.put(EmbeddingVectorCache.key(modelVersion, missTexts.get(j)), vec);
                }
            }
        }

        // 4. 构造 ES 文档（跳过 null 向量）
        List<EsDocument> docs = new ArrayList<>();
        for (int i = 0; i < chunks.size(); i++) {
            float[] vector = vectors.get(i);
            if (vector == null) {
                skipped[0]++;
                continue;
            }
            DocumentVector v = chunks.get(i);
            docs.add(new EsDocument(
                    fileMd5 + ":" + v.getChunkId(),
                    fileMd5,
                    v.getChunkId(),
                    v.getTextContent(),
                    vector,
                    modelVersion,
                    userId,
                    orgTag,
                    isPublic,
                    fileName,
                    v.getBlockType(),
                    v.getHeadingPath(),
                    v.getPageNo(),
                    v.getTableMarkdown(),
                    v.getParentChunkId()
            ));
        }
        return docs;
    }

    /**
     * 生成参与 embedding 的语义化文本：
     * - table 块：表格 Markdown 原文（含表头与数值，提升表格召回）；
     * - 其他块：正文文本；
     * - 超长文本截断（bge-m3/Qwen3 长表格免截断，但保留安全上限）。
     */
    private static final int EMBEDDING_MAX_CHARS = 6000;

    private String embeddingText(DocumentVector v) {
        String text;
        if ("table".equalsIgnoreCase(v.getBlockType())
                && v.getTableMarkdown() != null && !v.getTableMarkdown().isBlank()) {
            text = v.getTableMarkdown();
        } else {
            text = v.getTextContent();
        }
        // 截断超长文本（表格 Markdown 或长段落可能超 token 上限），避免 API 400
        if (text != null && text.length() > EMBEDDING_MAX_CHARS) {
            return text.substring(0, EMBEDDING_MAX_CHARS);
        }
        return text;
    }
}
