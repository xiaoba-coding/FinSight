package com.yizhaoqi.smartpai.service;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.elasticsearch.core.BulkRequest;
import co.elastic.clients.elasticsearch.core.BulkResponse;
import co.elastic.clients.elasticsearch.core.DeleteByQueryRequest;
import co.elastic.clients.elasticsearch.core.bulk.BulkOperation;
import co.elastic.clients.elasticsearch.core.bulk.BulkResponseItem;
import com.yizhaoqi.smartpai.entity.EsDocument;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.util.List;

/**
 * Elasticsearch 操作封装服务（模块03）
 *
 * 支持指定目标索引（IndexRouter.current()），默认写入 knowledge_base 别名；
 * deleteByFileMd5 支持 waitFor 刷新（幂等先删后写）。
 */
@Service
public class ElasticsearchService {

    private static final Logger logger = LoggerFactory.getLogger(ElasticsearchService.class);

    @Autowired
    private ElasticsearchClient esClient;

    @Autowired
    private IndexRouter indexRouter;

    /**
     * 批量索引文档到当前路由索引（默认 knowledge_base）
     *
     * @param documents 文档列表，每个文档都将被索引到 Elasticsearch 中
     */
    public void bulkIndex(List<EsDocument> documents) {
        bulkIndex(documents, indexRouter.current());
    }

    /**
     * 批量索引文档到指定目标索引（分批提交，单批不超过 BULK_BATCH_SIZE 条）
     *
     * 2048 维向量 + 表格文本使单文档可达数十 KB，全量一次 bulk 易触发
     * ES 413 Request Entity Too Large（http.max_content_length 默认 100MB），故分批提交。
     *
     * @param documents   文档列表
     * @param targetIndex 目标索引名（蓝绿重建窗口期写入 v2 物理索引）
     */
    public void bulkIndex(List<EsDocument> documents, String targetIndex) {
        // 单批上限：300 文档 × ~80KB ≈ 24MB，远低于 ES 默认 100MB 限制
        final int BULK_BATCH_SIZE = 300;
        try {
            logger.info("开始批量索引文档到 Elasticsearch，文档数量: {}, 索引: {}, 分批: {}",
                    documents.size(), targetIndex,
                    (documents.size() + BULK_BATCH_SIZE - 1) / BULK_BATCH_SIZE);

            int indexed = 0;
            for (int start = 0; start < documents.size(); start += BULK_BATCH_SIZE) {
                List<EsDocument> batch = documents.subList(
                        start, Math.min(start + BULK_BATCH_SIZE, documents.size()));

                // 将批次文档转换为批量操作列表，id 使用 fileMd5:chunkId 确定性覆盖写
                List<BulkOperation> bulkOperations = batch.stream()
                        .map(doc -> BulkOperation.of(op -> op.index(idx -> idx
                                .index(targetIndex)
                                .id(doc.getId())
                                .document(doc)
                        )))
                        .toList();

                BulkRequest request = BulkRequest.of(b -> b.operations(bulkOperations));
                BulkResponse response = esClient.bulk(request);

                if (response.errors()) {
                    logger.error("批量索引过程中发生错误:");
                    for (BulkResponseItem item : response.items()) {
                        if (item.error() != null) {
                            logger.error("文档索引失败 - ID: {}, 错误: {}", item.id(), item.error().reason());
                        }
                    }
                    throw new RuntimeException("批量索引部分失败，请检查日志");
                }
                indexed += batch.size();
                logger.info("批次索引完成 {}/{}", indexed, documents.size());
            }
            logger.info("批量索引成功完成，文档数量: {}, 索引: {}", documents.size(), targetIndex);
        } catch (Exception e) {
            logger.error("批量索引失败，文档数量: {}, 索引: {}", documents.size(), targetIndex, e);
            throw new RuntimeException("批量索引失败", e);
        }
    }

    /**
     * 根据 fileMd5 删除当前路由索引中的文档（兼容旧调用）
     *
     * @param fileMd5 文件指纹
     */
    public void deleteByFileMd5(String fileMd5) {
        deleteByFileMd5(fileMd5, indexRouter.current(), false);
    }

    /**
     * 根据 fileMd5 从指定索引删除文档
     *
     * @param fileMd5   文件指纹
     * @param targetIndex 目标索引
     * @param waitFor   是否等待 refresh（幂等先删后写时传 true）
     */
    public void deleteByFileMd5(String fileMd5, String targetIndex, boolean waitFor) {
        try {
            DeleteByQueryRequest request = DeleteByQueryRequest.of(d -> d
                    .index(targetIndex)
                    .query(q -> q.term(t -> t.field("fileMd5").value(fileMd5)))
                    .conflicts(co.elastic.clients.elasticsearch._types.Conflicts.Proceed) // 版本冲突继续，避免与异步删除/并发写 409 中止
                    .refresh(waitFor));
            esClient.deleteByQuery(request);
            logger.info("已从索引 {} 删除 fileMd5={} 的文档", targetIndex, fileMd5);
        } catch (Exception e) {
            throw new RuntimeException("删除文档失败", e);
        }
    }
}
