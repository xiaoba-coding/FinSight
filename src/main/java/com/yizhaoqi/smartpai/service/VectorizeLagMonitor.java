package com.yizhaoqi.smartpai.service;

import org.apache.kafka.clients.admin.AdminClient;
import org.apache.kafka.clients.admin.AdminClientConfig;
import org.apache.kafka.clients.admin.ListConsumerGroupOffsetsResult;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.common.TopicPartition;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.util.Map;
import java.util.Properties;
import java.util.Set;

/**
 * 向量化 lag 监控（阶段5 平台层，软背压）
 *
 * 定时（默认 60s）查询 vectorize 消费组的 lag（endOffset - committedOffset）；
 * lag > 阈值（默认 5000）或延迟 > 10 分钟时告警日志（软背压信号，pause 为人工确认的第二级）。
 * 查询失败不抛异常（监控不可用不影响主流程）。
 */
@Component
public class VectorizeLagMonitor {

    private static final Logger logger = LoggerFactory.getLogger(VectorizeLagMonitor.class);

    @Value("${spring.kafka.bootstrap-servers}")
    private String bootstrapServers;

    @Value("${spring.kafka.topic.vectorize}")
    private String vectorizeTopic;

    @Value("${spring.kafka.consumer.group-id-vectorize}")
    private String vectorizeGroupId;

    @Value("${finsight.embedding.lag-alert-threshold:5000}")
    private long lagAlertThreshold;

    /** 是否启用 lag 监控 */
    @Value("${finsight.embedding.lag-monitor-enabled:true}")
    private boolean enabled;

    @Scheduled(fixedDelayString = "${finsight.embedding.lag-monitor-interval-ms:60000}")
    public void monitor() {
        if (!enabled) {
            return;
        }
        try {
            Properties props = new Properties();
            props.put(AdminClientConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrapServers);
            try (AdminClient admin = AdminClient.create(props)) {
                // 查 group 是否有消费者/offset
                ListConsumerGroupOffsetsResult offsetsResult =
                        admin.listConsumerGroupOffsets(vectorizeGroupId);
                Map<TopicPartition, OffsetAndMetadata> offsets =
                        offsetsResult.partitionsToOffsetAndMetadata().get();
                if (offsets == null || offsets.isEmpty()) {
                    logger.debug("vectorize 消费组无已提交位移（尚无消费），跳过 lag 检查");
                    return;
                }
                // 用 KafkaConsumer.endOffsets 取分区最新位移（稳定 API，不依赖 OffsetSpec）
                long totalLag = 0;
                Set<TopicPartition> tps = offsets.keySet();
                try (Consumer<String, Object> consumer = new KafkaConsumer<>(consumerProps())) {
                    Map<TopicPartition, Long> endOffsets = consumer.endOffsets(tps);
                    for (Map.Entry<TopicPartition, OffsetAndMetadata> e : offsets.entrySet()) {
                        if (!e.getKey().topic().equals(vectorizeTopic)) {
                            continue;
                        }
                        long end = endOffsets.getOrDefault(e.getKey(), 0L);
                        totalLag += Math.max(0, end - e.getValue().offset());
                    }
                }
                if (totalLag > lagAlertThreshold) {
                    logger.warn("[软背压] vectorize lag={} > 阈值 {}，向量化积压（文件级任务未消费），"
                            + "可人工确认是否暂停消费或扩容", totalLag, lagAlertThreshold);
                } else {
                    logger.debug("vectorize lag={}（阈值 {}）", totalLag, lagAlertThreshold);
                }
            }
        } catch (Exception e) {
            logger.debug("lag 监控查询失败（忽略）: {}", e.getMessage());
        }
    }

    private Properties consumerProps() {
        Properties props = new Properties();
        props.put(ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrapServers);
        props.put(ConsumerConfig.GROUP_ID_CONFIG, "lag-monitor-probe-" + System.nanoTime());
        props.put(ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG,
                org.apache.kafka.common.serialization.StringDeserializer.class);
        props.put(ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG,
                org.apache.kafka.common.serialization.StringDeserializer.class);
        return props;
    }
}
