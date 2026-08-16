package com.yizhaoqi.smartpai.service;

import com.yizhaoqi.smartpai.model.VectorizeTask;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

/**
 * 向量化任务生产者（阶段5 平台层）
 *
 * 解析（FileProcessingConsumer）完成后投递文件级向量化任务，解析与向量化解耦；
 * 消息仅含元数据（fileMd5/userId/orgTag/isPublic/indexName），chunk 由消费端分页拉取。
 * 依赖 Kafka 生产者可靠投递（acks=all + 幂等）。
 */
@Component
public class VectorizeTaskProducer {

    private static final Logger logger = LoggerFactory.getLogger(VectorizeTaskProducer.class);

    private final KafkaTemplate<String, Object> kafkaTemplate;
    private final String vectorizeTopic;

    public VectorizeTaskProducer(KafkaTemplate<String, Object> kafkaTemplate,
                                 com.yizhaoqi.smartpai.config.KafkaConfig kafkaConfig) {
        this.kafkaTemplate = kafkaTemplate;
        this.vectorizeTopic = kafkaConfig.getVectorizeTopic();
    }

    /**
     * 投递向量化任务（key=fileMd5 保证同文件分区有序）
     *
     * 注意：KafkaTemplate 为事务性 producer（transactional-id-prefix），
     * 在无事务边界（如 @KafkaListener 方法）直接 send 会抛 "No transaction is in process"，
     * 必须用 executeInTransaction 开启事务（与 UploadController.mergeFile 同一模式）。
     */
    public void send(VectorizeTask task) {
        try {
            kafkaTemplate.executeInTransaction(kt ->
                    kt.send(vectorizeTopic, task.getFileMd5(), task));
            logger.info("向量化任务已投递，fileMd5: {}, index: {}",
                    task.getFileMd5(), task.getIndexName() == null ? "默认" : task.getIndexName());
        } catch (Exception e) {
            logger.error("向量化任务投递异常，fileMd5: {}", task.getFileMd5(), e);
            throw new RuntimeException("向量化任务投递失败", e);
        }
    }
}
