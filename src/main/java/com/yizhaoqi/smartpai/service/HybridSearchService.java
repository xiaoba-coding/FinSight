package com.yizhaoqi.smartpai.service;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.elasticsearch._types.query_dsl.BoolQuery;
import co.elastic.clients.elasticsearch.core.SearchResponse;
import co.elastic.clients.elasticsearch.core.search.Hit;
import com.yizhaoqi.smartpai.client.EmbeddingClient;
import com.yizhaoqi.smartpai.entity.EsDocument;
import com.yizhaoqi.smartpai.entity.SearchResult;
import com.yizhaoqi.smartpai.model.User;
import com.yizhaoqi.smartpai.exception.CustomException;
import com.yizhaoqi.smartpai.repository.UserRepository;
import com.yizhaoqi.smartpai.repository.FileUploadRepository;
import com.yizhaoqi.smartpai.model.FileUpload;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import java.util.*;

/**
 * 混合搜索服务（模块04，FinSight 真双路改造）
 *
 * 检索流程：KNN 向量路（topK*30）∪ BM25 关键词路（topK*30）→ 按 (fileMd5,chunkId) 去重合并
 * → {@link FinanceRerankRule} 财务规则粗排（表格完整性/指标对齐/跨期/块类型）
 * → {@link RerankClient} Qwen3-Reranker 交叉编码器精排（可选，失败降级规则分）→ topK。
 *
 * 权限过滤：userId 双值（原值+数字ID）+ isPublic + orgTag 层级。
 * 修复：原实现 field("public") 恒 0 命中（mapping 实为 isPublic）。
 */
@Service
public class HybridSearchService {

    private static final Logger logger = LoggerFactory.getLogger(HybridSearchService.class);

    @Autowired
    private ElasticsearchClient esClient;

    @Autowired
    private EmbeddingClient embeddingClient;

    @Autowired
    private UserService userService;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private OrgTagCacheService orgTagCacheService;

    @Autowired
    private FileUploadRepository fileUploadRepository;

    @Autowired
    private FinanceRerankRule financeRerankRule;

    @Autowired
    private RerankClient rerankClient;

    /**
     * 带权限的混合搜索（默认启用 Rerank 精排）
     *
     * @param query  查询字符串
     * @param userId 用户ID
     * @param topK   返回结果数量
     * @return 搜索结果列表（已精排）
     */
    public List<SearchResult> searchWithPermission(String query, String userId, int topK) {
        return searchWithPermission(query, userId, topK, true, "knowledge_base");
    }

    /**
     * 带权限的混合搜索（rerankEnabled 供评测新旧两路对比）
     *
     * @param query         查询字符串
     * @param userId        用户ID
     * @param topK          返回结果数量
     * @param rerankEnabled true=规则粗排+交叉编码器精排；false=仅双路+规则粗排（旧路对比）
     * @return 搜索结果列表
     */
    public List<SearchResult> searchWithPermission(String query, String userId, int topK, boolean rerankEnabled) {
        return searchWithPermission(query, userId, topK, rerankEnabled, "knowledge_base");
    }

    /**
     * 带权限的混合搜索（rerankEnabled + indexName：A/B 评测可指定向量索引，默认 knowledge_base）
     *
     * @param query         查询字符串
     * @param userId        用户ID
     * @param topK          返回结果数量
     * @param rerankEnabled true=规则粗排+交叉编码器精排；false=仅双路+规则粗排（旧路对比）
     * @param indexName     检索目标索引（默认 knowledge_base 别名）
     * @return 搜索结果列表
     */
    public List<SearchResult> searchWithPermission(String query, String userId, int topK, boolean rerankEnabled, String indexName) {
        logger.debug("开始带权限混合搜索，查询: {}, 用户ID: {}, topK: {}, rerank: {}, index: {}",
                query, userId, topK, rerankEnabled, indexName);
        try {
            List<String> userEffectiveTags = getUserEffectiveOrgTags(userId);
            String userDbId = getUserDbId(userId);

            List<Float> queryVector = embedToVectorList(query);
            if (queryVector == null) {
                logger.warn("向量生成失败，仅使用文本匹配进行搜索");
                return textOnlySearchWithPermission(query, userDbId, userEffectiveTags, topK, indexName);
            }

            int recallK = topK * 30;

            // 1) KNN 向量路（带权限过滤）
            // 注意：ES 8.10 中 knn 与 query 同时存在是"并集"而非过滤，
            // 权限过滤必须放在 knn 参数内部的 filter（ES 8.8+ knn.filter）才生效
            co.elastic.clients.elasticsearch.core.SearchRequest knnReq =
                    co.elastic.clients.elasticsearch.core.SearchRequest.of(s -> s
                            .index(indexName)
                            .knn(kn -> kn
                                    .field("vector")
                                    .queryVector(queryVector)
                                    .k(recallK)
                                    .numCandidates(recallK)
                                    .filter(permissionQuery(userDbId, userEffectiveTags))
                            )
                            .query(q -> q.bool(b -> b.filter(permissionQuery(userDbId, userEffectiveTags))))
                            .size(recallK));
            logger.debug("KNN路ES查询query: {}", knnReq.query() == null ? "null" : knnReq.query().toString());
            logger.debug("KNN路ES查询knn: {}", knnReq.knn() == null ? "null" : knnReq.knn().toString());
            SearchResponse<EsDocument> knnResponse = esClient.search(knnReq, EsDocument.class);

            // 2) BM25 关键词路（带权限过滤，minScore 对齐旧 textOnly 链路）
            SearchResponse<EsDocument> bm25Response = esClient.search(s -> s
                    .index(indexName)
                    .query(q -> q.bool(b -> b
                            .must(m -> m.match(ma -> ma.field("textContent").query(query)))
                            .filter(permissionQuery(userDbId, userEffectiveTags))
                    ))
                    .minScore(0.3d)
                    .size(recallK), EsDocument.class);

            // 3) 并集去重（key=fileMd5:chunkId；保留双路分）
            Map<String, SearchResult> merged = new LinkedHashMap<>();
            for (Hit<EsDocument> hit : knnResponse.hits().hits()) {
                EsDocument doc = hit.source();
                if (doc == null) continue;
                SearchResult r = toSearchResult(doc);
                r.setKnnScore(hit.score());
                merged.put(key(doc), r);
            }
            for (Hit<EsDocument> hit : bm25Response.hits().hits()) {
                EsDocument doc = hit.source();
                if (doc == null) continue;
                String k = key(doc);
                SearchResult r = merged.get(k);
                if (r == null) {
                    r = toSearchResult(doc);
                    merged.put(k, r);
                }
                r.setBm25Score(normalizeBm25(hit.score()));
            }

            // 4) 财务规则粗排：融合双路分+规则分，hitTerms 高亮词
            List<SearchResult> candidates = new ArrayList<>(merged.values());
            List<String> hitTerms = financeRerankRule.extractMetricTerms(query);
            for (SearchResult r : candidates) {
                r.setScore(financeRerankRule.fusedScore(r, query));
                r.setHitTerms(hitTerms);
            }
            candidates.sort(Comparator.comparing(SearchResult::getScore).reversed());

            // 5) Rerank 交叉编码器精排（可选，失败降级规则分排序）
            if (rerankEnabled) {
                List<SearchResult> top50 = candidates.size() > 50 ? candidates.subList(0, 50) : candidates;
                List<Double> rerankScores = rerankClient.rerank(query, top50);
                if (rerankScores != null) {
                    for (int i = 0; i < top50.size(); i++) {
                        top50.get(i).setRerankScore(rerankScores.get(i));
                    }
                    top50.sort(Comparator.comparing(
                            (SearchResult r) -> r.getRerankScore() == null ? 0.0 : r.getRerankScore(),
                            Comparator.reverseOrder()));
                }
            }

            // 取 topK
            List<SearchResult> results = candidates.stream().limit(topK).toList();
            logger.debug("混合搜索完成，返回 {} 条", results.size());
            attachFileNames(new ArrayList<>(results));
            return results;
        } catch (Exception e) {
            logger.error("带权限的混合搜索失败", e);
            try {
                logger.info("尝试使用纯文本搜索作为后备方案");
                return textOnlySearchWithPermission(query, getUserDbId(userId), getUserEffectiveOrgTags(userId), topK, indexName);
            } catch (Exception fallbackError) {
                logger.error("后备搜索也失败", fallbackError);
                return Collections.emptyList();
            }
        }
    }

    /**
     * 表格专用检索（模块05 计算引擎用）：仅召回 blockType=table 的块
     *
     * 通用混合检索的 topK 往往被正文段落占据，而确定性计算需要财务表格；
     * 当通用检索结果无表格块时，计算链路改用本方法获取表格证据。
     * 采用 KNN 语义 + BM25 双路（长句查询对 BM25 命中差，语义路兜底），阈值放宽。
     *
     * @param query  查询字符串（含年份/指标更佳）
     * @param userId 用户ID
     * @param topK   返回数量
     * @return 表格块结果列表
     */
    public List<SearchResult> searchTablesWithPermission(String query, String userId, int topK) {
        return searchTablesWithPermission(query, userId, topK, "knowledge_base");
    }

    /**
     * 表格专用检索（模块05 计算引擎用）：仅召回 blockType=table 的块
     *
     * 通用混合检索的 topK 往往被正文段落占据，而确定性计算需要财务表格；
     * 当通用检索结果无表格块时，计算链路改用本方法获取表格证据。
     * 采用 KNN 语义 + BM25 双路（长句查询对 BM25 命中差，语义路兜底），阈值放宽。
     *
     * @param query     查询字符串（含年份/指标更佳）
     * @param userId    用户ID
     * @param topK      返回数量
     * @param indexName 检索目标索引（默认 knowledge_base 别名）
     * @return 表格块结果列表
     */
    public List<SearchResult> searchTablesWithPermission(String query, String userId, int topK, String indexName) {
        logger.debug("表格专用检索，查询: {}, 用户ID: {}, topK: {}, index: {}", query, userId, topK, indexName);
        try {
            List<String> userEffectiveTags = getUserEffectiveOrgTags(userId);
            String userDbId = getUserDbId(userId);
            int recallK = topK * 30;

            // 表格检索用指标词（"营业总收入"）而非完整长句：长句 BM25 命中差且易召回不相关表格
            List<String> terms = financeRerankRule.extractMetricTerms(query);
            String tableQuery = terms.isEmpty() ? query : String.join(" ", terms);
            logger.debug("表格检索指标词: {}", tableQuery);

            Map<String, SearchResult> merged = new LinkedHashMap<>();

            // 1) KNN 语义路（table filter；knn.filter 保证权限与类型过滤在 KNN 内部生效）
            List<Float> queryVector = embedToVectorList(query);
            if (queryVector != null) {
                SearchResponse<EsDocument> knnResp = esClient.search(s -> s
                        .index(indexName)
                        .knn(kn -> kn
                                .field("vector").queryVector(queryVector).k(recallK).numCandidates(recallK)
                                .filter(f -> f.bool(bf -> bf
                                        .filter(permissionQuery(userDbId, userEffectiveTags))
                                        .filter(tf -> tf.term(t -> t.field("blockType").value("table"))))))
                        .query(q -> q.bool(b -> b
                                .filter(permissionQuery(userDbId, userEffectiveTags))
                                .filter(f -> f.term(t -> t.field("blockType").value("table")))))
                        .size(recallK), EsDocument.class);
                for (Hit<EsDocument> hit : knnResp.hits().hits()) {
                    if (hit.source() == null) continue;
                    SearchResult r = toSearchResult(hit.source());
                    r.setKnnScore(hit.score());
                    merged.putIfAbsent(key(hit.source()), r);
                }
            }

            // 2) BM25 关键词路（指标词匹配 headingPath 与表格内容，minScore 放宽）
            SearchResponse<EsDocument> bm25Resp = esClient.search(s -> s
                    .index(indexName)
                    .query(q -> q.bool(b -> b
                            .should(sh -> sh.multiMatch(mm -> mm
                                    .fields("tableMarkdown", "headingPath")
                                    .query(tableQuery)))
                            .filter(permissionQuery(userDbId, userEffectiveTags))
                            .filter(f -> f.term(t -> t.field("blockType").value("table")))))
                    .minScore(0.05d)
                    .size(recallK), EsDocument.class);
            for (Hit<EsDocument> hit : bm25Resp.hits().hits()) {
                if (hit.source() == null) continue;
                SearchResult r = merged.get(key(hit.source()));
                if (r == null) {
                    r = toSearchResult(hit.source());
                    merged.put(key(hit.source()), r);
                }
                r.setBm25Score(normalizeBm25(hit.score()));
            }

            // 融合分排序（双路分 + 规则分辅助；表格完整性加权）
            List<SearchResult> results = new ArrayList<>(merged.values());
            for (SearchResult r : results) {
                r.setScore(financeRerankRule.fusedScore(r, tableQuery));
            }
            results.sort(Comparator.comparing(SearchResult::getScore).reversed());
            results = results.stream().limit(topK).toList();

            logger.debug("表格专用检索返回 {} 条", results.size());
            attachFileNames(new ArrayList<>(results));
            return results;
        } catch (Exception e) {
            logger.error("表格专用检索失败", e);
            return Collections.emptyList();
        }
    }

    // ------------------------------------------------------------------
    // 双路检索辅助
    // ------------------------------------------------------------------

    /**
     * 构造权限过滤查询（返回 Query）：userId 双值或 isPublic 或 orgTag 层级
     * 修复：tags 为空时用 matchNone 而非空 bool（空 bool 会匹配所有文档，导致权限过滤失效）
     */
    private co.elastic.clients.elasticsearch._types.query_dsl.Query permissionQuery(
            String userDbId, List<String> userEffectiveTags) {
        co.elastic.clients.elasticsearch._types.query_dsl.BoolQuery.Builder b =
                new co.elastic.clients.elasticsearch._types.query_dsl.BoolQuery.Builder();
        // 条件1: 用户自己的文档（userId 匹配数字ID口径）
        b.should(s1 -> s1.term(t -> t.field("userId").value(userDbId)));
        // 条件2: 公开文档（修复：mapping 字段名为 isPublic，原 field("public") 恒 0 命中）
        b.should(s2 -> s2.term(t -> t.field("isPublic").value(true)));
        // 条件3: 组织标签（层级）
        if (userEffectiveTags == null || userEffectiveTags.isEmpty()) {
            b.should(s3 -> s3.matchNone(mn -> mn));
        } else {
            co.elastic.clients.elasticsearch._types.query_dsl.BoolQuery.Builder tagBool =
                    new co.elastic.clients.elasticsearch._types.query_dsl.BoolQuery.Builder();
            userEffectiveTags.forEach(tag -> tagBool.should(sh -> sh.term(t -> t.field("orgTag").value(tag))));
            b.should(new co.elastic.clients.elasticsearch._types.query_dsl.Query.Builder()
                    .bool(tagBool.build()).build());
        }
        return new co.elastic.clients.elasticsearch._types.query_dsl.Query.Builder()
                .bool(b.build()).build();
    }

    /**
     * EsDocument → SearchResult（携带 FinSight 分块元数据）
     */
    private SearchResult toSearchResult(EsDocument doc) {
        SearchResult r = new SearchResult(
                doc.getFileMd5(), doc.getChunkId(), doc.getTextContent(), null,
                doc.getUserId(), doc.getOrgTag(), doc.isPublic());
        // fileName 优先取 ES 文档自带（新入库数据已写入），缺失由 attachFileNames 从 file_upload 回查
        r.setFileName(doc.getFileName());
        r.setBlockType(doc.getBlockType());
        r.setHeadingPath(doc.getHeadingPath());
        r.setPageNo(doc.getPageNo());
        r.setTableMarkdown(doc.getTableMarkdown());
        r.setParentChunkId(doc.getParentChunkId());
        return r;
    }

    private String key(EsDocument doc) {
        return doc.getFileMd5() + ":" + doc.getChunkId();
    }

    /**
     * BM25 分数归一化到 0-1（BM25 无界，sigmoid 映射到 0-1）
     */
    private double normalizeBm25(double raw) {
        // BM25 典型值 0-15，1/(1+exp(-raw/3)) 映射到 0-1
        return 1.0 / (1.0 + Math.exp(-raw / 3.0));
    }

    /**
     * 仅使用文本匹配的带权限搜索方法（旧链路保留）
     */
    private List<SearchResult> textOnlySearchWithPermission(String query, String userDbId, List<String> userEffectiveTags, int topK, String indexName) {
        try {
            SearchResponse<EsDocument> response = esClient.search(s -> s
                    .index(indexName)
                    .query(q -> q.bool(b -> b
                            .must(m -> m.match(ma -> ma.field("textContent").query(query)))
                            .filter(f -> f.bool(bf -> bf
                                    .should(s1 -> s1.term(t -> t.field("userId").value(userDbId)))
                                    .should(s2 -> s2.term(t -> t.field("isPublic").value(true)))
                                    .should(s3 -> {
                                        if (userEffectiveTags.isEmpty()) {
                                            return s3.matchNone(mn -> mn);
                                        } else {
                                            return s3.bool(inner -> {
                                                userEffectiveTags.forEach(tag -> inner.should(sh -> sh.term(t -> t.field("orgTag").value(tag))));
                                                return inner;
                                            });
                                        }
                                    })
                            ))
                    ))
                    .minScore(0.3d)
                    .size(topK), EsDocument.class);

            List<SearchResult> results = response.hits().hits().stream()
                    .map(hit -> toSearchResult(hit.source()))
                    .toList();
            attachFileNames(new ArrayList<>(results));
            return results;
        } catch (Exception e) {
            logger.error("纯文本搜索失败", e);
            return new ArrayList<>();
        }
    }

    /**
     * 原始搜索方法（无权限过滤，向后兼容）
     */
    public List<SearchResult> search(String query, int topK) {
        return search(query, topK, "knowledge_base");
    }

    /**
     * 原始搜索方法（无权限过滤，向后兼容；indexName 供 A/B 评测指定索引）
     */
    public List<SearchResult> search(String query, int topK, String indexName) {
        try {
            List<Float> queryVector = embedToVectorList(query);
            if (queryVector == null) {
                logger.warn("向量生成失败，仅使用文本匹配进行搜索");
                return textOnlySearch(query, topK, indexName);
            }
            SearchResponse<EsDocument> response = esClient.search(s -> s
                    .index(indexName)
                    .knn(kn -> kn.field("vector").queryVector(queryVector).k(topK * 30).numCandidates(topK * 30))
                    .query(q -> q.match(m -> m.field("textContent").query(query)))
                    .size(topK), EsDocument.class);
            return response.hits().hits().stream()
                    .map(hit -> {
                        EsDocument doc = hit.source();
                        return new SearchResult(doc.getFileMd5(), doc.getChunkId(), doc.getTextContent(), hit.score());
                    })
                    .toList();
        } catch (Exception e) {
            logger.error("搜索失败", e);
            try {
                return textOnlySearch(query, topK, indexName);
            } catch (Exception fallbackError) {
                logger.error("后备搜索也失败", fallbackError);
                throw new RuntimeException("搜索完全失败", fallbackError);
            }
        }
    }

    /**
     * 仅使用文本匹配的搜索方法（向后兼容）
     */
    private List<SearchResult> textOnlySearch(String query, int topK, String indexName) throws Exception {
        SearchResponse<EsDocument> response = esClient.search(s -> s
                .index(indexName)
                .query(q -> q.match(m -> m.field("textContent").query(query)))
                .size(topK), EsDocument.class);
        return response.hits().hits().stream()
                .map(hit -> {
                    EsDocument doc = hit.source();
                    return new SearchResult(doc.getFileMd5(), doc.getChunkId(), doc.getTextContent(), hit.score());
                })
                .toList();
    }

    /**
     * 生成查询向量，返回 List&lt;Float&gt;，失败时返回 null
     */
    private List<Float> embedToVectorList(String text) {
        try {
            List<float[]> vecs = embeddingClient.embed(List.of(text));
            if (vecs == null || vecs.isEmpty()) {
                logger.warn("生成的向量为空");
                return null;
            }
            float[] raw = vecs.get(0);
            List<Float> list = new ArrayList<>(raw.length);
            for (float v : raw) {
                list.add(v);
            }
            return list;
        } catch (Exception e) {
            logger.error("生成向量失败", e);
            return null;
        }
    }

    /**
     * 获取用户的有效组织标签（包含层级关系）
     */
    private List<String> getUserEffectiveOrgTags(String userId) {
        try {
            User user;
            try {
                Long userIdLong = Long.parseLong(userId);
                user = userRepository.findById(userIdLong)
                        .orElseThrow(() -> new CustomException("User not found with ID: " + userId, HttpStatus.NOT_FOUND));
            } catch (NumberFormatException e) {
                user = userRepository.findByUsername(userId)
                        .orElseThrow(() -> new CustomException("User not found: " + userId, HttpStatus.NOT_FOUND));
            }
            return orgTagCacheService.getUserEffectiveOrgTags(user.getUsername());
        } catch (Exception e) {
            logger.error("获取用户有效组织标签失败: {}", e.getMessage(), e);
            return Collections.emptyList();
        }
    }

    /**
     * 获取用户的数据库ID用于权限过滤
     */
    private String getUserDbId(String userId) {
        try {
            User user;
            try {
                Long userIdLong = Long.parseLong(userId);
                user = userRepository.findById(userIdLong)
                        .orElseThrow(() -> new CustomException("User not found with ID: " + userId, HttpStatus.NOT_FOUND));
                return userIdLong.toString();
            } catch (NumberFormatException e) {
                user = userRepository.findByUsername(userId)
                        .orElseThrow(() -> new CustomException("User not found: " + userId, HttpStatus.NOT_FOUND));
                return user.getId().toString();
            }
        } catch (Exception e) {
            logger.error("获取用户数据库ID失败: {}", e.getMessage(), e);
            throw new RuntimeException("获取用户数据库ID失败", e);
        }
    }

    private void attachFileNames(List<SearchResult> results) {
        if (results == null || results.isEmpty()) {
            return;
        }
        try {
            Set<String> md5Set = results.stream()
                    .map(SearchResult::getFileMd5)
                    .collect(java.util.stream.Collectors.toSet());
            List<FileUpload> uploads = fileUploadRepository.findByFileMd5In(new ArrayList<>(md5Set));
            Map<String, String> md5ToName = uploads.stream()
                    .collect(java.util.stream.Collectors.toMap(FileUpload::getFileMd5, FileUpload::getFileName));
            // 只在 file_upload 查到记录时回填，不覆盖 ES 文档自带的 fileName（评测数据无记录时保持 null）
            results.forEach(r -> {
                String name = md5ToName.get(r.getFileMd5());
                if (name != null) {
                    r.setFileName(name);
                }
            });
        } catch (Exception e) {
            logger.error("补充文件名失败", e);
        }
    }
}
