package com.yizhaoqi.smartpai.consumer;

import com.yizhaoqi.smartpai.model.VectorizeTask;
import com.yizhaoqi.smartpai.repository.FileUploadRepository;
import com.yizhaoqi.smartpai.service.VectorizationService;
import lombok.extern.slf4j.Slf4j;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Service;

/**
 * 向量化消费者（阶段5 平台层异步化）
 *
 * 独立消费 vectorize topic（与解析解耦）：ChunkPageLoader 分页 → 缓存 → 限速 → embed → ES bulk
 * （核心逻辑在 VectorizationService，含幂等先删后写；失败由 Kafka ErrorHandler 重试 3s×4 后进 DLT）。
 * 并发 4（KafkaConfig.vectorizeKafkaListenerContainerFactory），消费位移天然断点续传。
 *
 * 解析状态回写：向量化完成 → file_upload.parse_status='success'（已入库）；
 * 异常 → 'failed' + errorMsg（继续抛出保持 Kafka 重试/DLT 语义）。
 */
@Service
@Slf4j
public class VectorizationConsumer {

    private final VectorizationService vectorizationService;
    private final FileUploadRepository fileUploadRepository;

    public VectorizationConsumer(VectorizationService vectorizationService,
                                 FileUploadRepository fileUploadRepository) {
        this.vectorizationService = vectorizationService;
        this.fileUploadRepository = fileUploadRepository;
    }

    @KafkaListener(topics = "#{kafkaConfig.getVectorizeTopic()}",
            groupId = "#{kafkaConfig.getVectorizeGroupId()}",
            containerFactory = "vectorizeKafkaListenerContainerFactory")
    public void consume(VectorizeTask task) {
        log.info("收到向量化任务: fileMd5={}, userId={}, orgTag={}, isPublic={}, index={}",
                task.getFileMd5(), task.getUserId(), task.getOrgTag(), task.isPublic(),
                task.getIndexName() == null ? "默认" : task.getIndexName());
        try {
            vectorizationService.vectorize(task.getFileMd5(), task.getUserId(), task.getOrgTag(),
                    task.isPublic(), task.getIndexName());
            log.info("向量化任务完成: fileMd5={}", task.getFileMd5());
            // 已入库：解析状态置 success
            updateParseStatus(task.getFileMd5(), task.getUserId(), "success", null);
        } catch (Exception e) {
            log.error("向量化任务失败: fileMd5={}", task.getFileMd5(), e);
            updateParseStatus(task.getFileMd5(), task.getUserId(), "failed", truncate(e.getMessage()));
            throw e; // 保持 Kafka 重试 / 死信语义
        }
    }

    /**
     * 回写解析状态到 file_upload（JPQL 局部更新，只动解析态字段；success 时清空 errorMsg；
     * 异常仅记日志不影响主链路）
     */
    private void updateParseStatus(String fileMd5, String userId, String parseStatus, String errorMsg) {
        try {
            // errorMsg 语义：failed 时传失败信息；success 传 null 清空残留
            String effectiveErrorMsg = "failed".equals(parseStatus) ? errorMsg : null;
            fileUploadRepository.updateParseStatus(fileMd5, userId, parseStatus, effectiveErrorMsg, null, null, null);
        } catch (Exception ex) {
            log.error("回写解析状态失败: fileMd5={}, userId={}, status={}", fileMd5, userId, parseStatus, ex);
        }
    }

    /** 截断错误信息到 error_msg 列长度（1024） */
    private String truncate(String message) {
        if (message == null) return null;
        return message.length() > 1000 ? message.substring(0, 1000) : message;
    }
}
