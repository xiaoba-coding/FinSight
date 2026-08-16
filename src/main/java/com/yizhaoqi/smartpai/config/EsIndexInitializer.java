package com.yizhaoqi.smartpai.config;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.elasticsearch.indices.*;
import co.elastic.clients.transport.endpoints.BooleanResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.io.Resource;
import org.springframework.stereotype.Component;
import org.apache.http.ConnectionClosedException;

import java.nio.charset.StandardCharsets;
import java.io.StringReader;
import java.nio.file.Files;

/**
 * ES 索引初始化器（模块03，mapping v2）
 *
 * 启动时保证 knowledge_base 索引存在且为 v2（_meta.version=2）：
 * - 索引不存在 → 按 v2 mapping 创建；
 * - 索引存在但版本非 v2 → 删除重建（M1 阶段数据可清，简化方案；M2 升级为蓝绿切换）。
 *
 * {@link #rebuildNow()} 供 EsAdminController（POST /api/es/reindex）手动触发。
 */
@Component
public class EsIndexInitializer implements CommandLineRunner {

    private static final Logger logger = LoggerFactory.getLogger(EsIndexInitializer.class);

    private static final String INDEX_NAME = "knowledge_base";
    private static final String TARGET_VERSION = "2";

    @Autowired
    private ElasticsearchClient esClient;

    @Autowired
    private com.yizhaoqi.smartpai.service.IndexRouter indexRouter;

    @Value("classpath:es-mappings/knowledge_base.json")
    private Resource mappingResource;

    @Override
    public void run(String... args) throws Exception {
        try {
            initializeIndex();
        } catch (Exception exception) {
            // 特别处理连接关闭异常，尝试重新连接
            if (exception instanceof ConnectionClosedException
                    || (exception.getCause() != null && exception.getCause() instanceof ConnectionClosedException)) {
                logger.error("Elasticsearch连接已关闭，等待5秒后重试...");
                try {
                    Thread.sleep(5000);
                    initializeIndex();
                } catch (Exception retryException) {
                    logger.error("重试初始化索引失败，请检查Elasticsearch连接配置: {}", retryException.getMessage());
                    throw new RuntimeException("初始化索引失败，重试也未能成功", retryException);
                }
            } else {
                throw new RuntimeException("初始化索引失败", exception);
            }
        }
    }

    /**
     * 初始化索引：不存在则创建；非 v2 mapping 则删除重建
     */
    public synchronized void initializeIndex() throws Exception {
        BooleanResponse existsResponse = esClient.indices().exists(ExistsRequest.of(e -> e.index(INDEX_NAME)));
        if (!existsResponse.value()) {
            createIndex();
            return;
        }

        // 读取索引结构，判断是否为 v2（含 blockType/headingPath 新字段）
        // 注意：knowledge_base 可能是别名（蓝绿切换后指向 knowledge_base_v2），
        // GET 返回的 key 是物理索引名而非别名，需遍历 values 取第一个。
        var getResponse = esClient.indices().get(GetIndexRequest.of(g -> g.index(INDEX_NAME)));
        boolean isV2 = false;
        var state = getResponse.result().values().stream().findFirst().orElse(null);
        if (state != null && state.mappings() != null && state.mappings().properties() != null) {
            var props = state.mappings().properties();
            isV2 = props.containsKey("blockType") && props.containsKey("headingPath");
        }

        if (isV2) {
            logger.info("索引 '{}' 已存在且为 v2 mapping", INDEX_NAME);
        } else {
            // 版本不匹配：删除重建（M1 数据可清；M2 将改为蓝绿 v1/v2 切换）
            logger.warn("索引 '{}' 非 v2 mapping，删除重建", INDEX_NAME);
            esClient.indices().delete(DeleteIndexRequest.of(d -> d.index(INDEX_NAME)));
            createIndex();
        }
    }

    /**
     * 手动触发索引重建（POST /api/es/reindex，限 ADMIN）
     */
    public synchronized void rebuildNow() throws Exception {
        logger.warn("手动触发索引重建: {}", INDEX_NAME);
        boolean exists = esClient.indices().exists(ExistsRequest.of(e -> e.index(INDEX_NAME))).value();
        if (exists) {
            esClient.indices().delete(DeleteIndexRequest.of(d -> d.index(INDEX_NAME)));
        }
        createIndex();
    }

    /**
     * 按 v2 mapping 创建索引
     */
    private void createIndex() throws Exception {
        String mappingJson = new String(
                Files.readAllBytes(mappingResource.getFile().toPath()), StandardCharsets.UTF_8);
        CreateIndexRequest createIndexRequest = CreateIndexRequest.of(c -> c
                .index(INDEX_NAME)
                .withJson(new StringReader(mappingJson)));
        esClient.indices().create(createIndexRequest);
        indexRouter.setRebuilding(false);
        logger.info("索引 '{}' v{} 已创建", INDEX_NAME, TARGET_VERSION);
    }
}
