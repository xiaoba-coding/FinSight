package com.yizhaoqi.smartpai.consumer;

import com.yizhaoqi.smartpai.config.KafkaConfig;
import com.yizhaoqi.smartpai.model.DocumentVector;
import com.yizhaoqi.smartpai.model.FileProcessingTask;
import com.yizhaoqi.smartpai.model.FileUpload;
import com.yizhaoqi.smartpai.model.VectorizeTask;
import com.yizhaoqi.smartpai.repository.DocumentVectorRepository;
import com.yizhaoqi.smartpai.repository.FileUploadRepository;
import com.yizhaoqi.smartpai.service.ParseService;
import com.yizhaoqi.smartpai.service.VectorizeTaskProducer;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Service;

import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/**
 * 文件处理消费者（Kafka 异步链路）
 *
 * 流程：确保文件落入 allowed-base-dir 白名单 → ParseService 主链路（Python 结构化解析 + 层级分块 + 入库）
 * → 投递向量化任务（阶段5：解析与向量化解耦，VectorizationConsumer 独立消费 vectorize topic）。
 * 扫描件 OCR 不可用（scannedOnly）时跳过向量化，仅保留占位块供人工核验。
 *
 * 解析状态回写（file_upload.parse_status，供前端轮询展示中间状态）：
 * pending(上传完成) → parsing(解析/分块处理中) → success(已入库) / failed(失败+errorMsg)；
 * 解析分块完成后先回写 chunkCount/tableChunks/totalPages（保持 parsing），
 * 向量化完成由 VectorizationConsumer 置 success。
 */
@Service
@Slf4j
public class FileProcessingConsumer {

    private final ParseService parseService;
    private final VectorizeTaskProducer vectorizeTaskProducer;
    private final FileUploadRepository fileUploadRepository;
    private final DocumentVectorRepository documentVectorRepository;
    @Autowired
    private KafkaConfig kafkaConfig;

    /** 文件落盘白名单根目录（finsight.python-parse.allowed-base-dir），防路径穿越 */
    @Value("${finsight.python-parse.allowed-base-dir}")
    private String allowedBaseDir;

    public FileProcessingConsumer(ParseService parseService, VectorizeTaskProducer vectorizeTaskProducer,
                                  FileUploadRepository fileUploadRepository, DocumentVectorRepository documentVectorRepository) {
        this.parseService = parseService;
        this.vectorizeTaskProducer = vectorizeTaskProducer;
        this.fileUploadRepository = fileUploadRepository;
        this.documentVectorRepository = documentVectorRepository;
    }

    /**
     * Kafka 任务处理：下载/校验文件 → 解析分块入库 → 投递向量化任务（异步解耦）
     */
    @KafkaListener(topics = "#{kafkaConfig.getFileProcessingTopic()}", groupId = "#{kafkaConfig.getFileProcessingGroupId()}")
    public void processTask(FileProcessingTask task) {
        log.info("Received task: {}", task);
        log.info("文件权限信息: userId={}, orgTag={}, isPublic={}",
                task.getUserId(), task.getOrgTag(), task.isPublic());

        try {
            // 0. 状态回写：开始解析/分块
            updateParseStatus(task.getFileMd5(), task.getUserId(), "parsing", null, null, null, null);

            // 1. 确保文件位于 allowed-base-dir 白名单（本地路径校验 / 远程下载）
            String localPath = ensureLocalFile(task.getFilePath(), task.getFileMd5());
            if (localPath == null) {
                throw new IOException("文件不可用，filePath: " + task.getFilePath());
            }

            // 2. 主链路：Python 结构化解析 + 层级分块 + 落库（Python 失败自动降级 Tika）
            ParseService.ParseOutcome outcome = parseService.parseAndSave(
                    task.getFileMd5(), localPath, task.getUserId(), task.getOrgTag(), task.isPublic());
            log.info("文件解析完成，fileMd5: {}, outcome: {}", task.getFileMd5(), outcome);

            // 3. 扫描件 OCR 不可用：跳过向量化，仅保留占位块 → 直接置已入库
            if (outcome.scannedOnly()) {
                log.warn("扫描件OCR不可用，跳过向量化，fileMd5: {}, message: {}", task.getFileMd5(), outcome.message());
                updateParseStatus(task.getFileMd5(), task.getUserId(), "success", outcome.message(), 1, 0, null);
                return;
            }

            // 4. 解析分块完成：回写分块构成（保持 parsing，向量化完成后置 success）
            int[] stats = collectChunkStats(task.getFileMd5());
            updateParseStatus(task.getFileMd5(), task.getUserId(), "parsing", null,
                    outcome.chunkCount(), stats[0], stats[1]);

            // 5. 投递向量化任务（阶段5：异步解耦；VectorizationConsumer 消费 vectorize topic）
            vectorizeTaskProducer.send(new VectorizeTask(
                    task.getFileMd5(), task.getUserId(), task.getOrgTag(), task.isPublic(), null));
        } catch (Exception e) {
            log.error("Error processing task: {}", task, e);
            // 回写失败状态（Kafka 重试/DLT 后最终一致）
            updateParseStatus(task.getFileMd5(), task.getUserId(), "failed", truncate(e.getMessage()), null, null, null);
            // 抛出异常让 Kafka 的 DefaultErrorHandler 捕获并触发重试 / 死信
            throw new RuntimeException("Error processing task", e);
        }
    }

    /**
     * 统计分块构成：返回 {tableChunks, totalPages}（从 document_vectors 聚合，页面数为最大物理页）
     */
    private int[] collectChunkStats(String fileMd5) {
        List<DocumentVector> vectors = documentVectorRepository.findByFileMd5(fileMd5);
        int tableChunks = 0;
        int totalPages = 0;
        for (DocumentVector vector : vectors) {
            if ("table".equalsIgnoreCase(vector.getBlockType())) {
                tableChunks++;
            }
            if (vector.getPageNo() != null && vector.getPageNo() > totalPages) {
                totalPages = vector.getPageNo();
            }
        }
        return new int[]{tableChunks, totalPages};
    }

    /**
     * 回写解析状态到 file_upload（JPQL 局部更新，只动解析态五列，不覆盖 status/mergedAt；
     * 异常仅记日志不影响主链路）
     */
    private void updateParseStatus(String fileMd5, String userId, String parseStatus,
                                   String errorMsg, Integer chunkCount, Integer tableChunks, Integer totalPages) {
        try {
            // errorMsg 语义：failed 时传失败信息；其他状态传 null 清空残留
            String effectiveErrorMsg = "failed".equals(parseStatus) ? errorMsg : null;
            fileUploadRepository.updateParseStatus(fileMd5, userId, parseStatus,
                    effectiveErrorMsg, chunkCount, tableChunks, totalPages);
        } catch (Exception ex) {
            log.error("回写解析状态失败: fileMd5={}, userId={}, status={}", fileMd5, userId, parseStatus, ex);
        }
    }

    /** 截断错误信息到 error_msg 列长度（1024） */
    private String truncate(String message) {
        if (message == null) return null;
        return message.length() > 1000 ? message.substring(0, 1000) : message;
    }

    /**
     * 确保文件位于 allowed-base-dir 白名单内：
     * - 已是白名单内的本地文件：直接使用（canonical path 校验防路径穿越）；
     * - 远程 URL / 其他路径：下载到 allowed-base-dir/{md5}.pdf。
     *
     * @param filePath 任务中的文件路径或 URL
     * @param fileMd5  文件 MD5（下载文件名）
     * @return 白名单内的本地绝对路径；失败返回 null
     */
    private String ensureLocalFile(String filePath, String fileMd5) {
        try {
            // 本地文件且在白名单内 → 直接用
            if (filePath != null && !filePath.startsWith("http://") && !filePath.startsWith("https://")) {
                File file = new File(filePath);
                if (file.exists() && file.isFile()) {
                    String canonical = file.getCanonicalPath();
                    if (canonical.startsWith(new File(allowedBaseDir).getCanonicalPath())) {
                        log.info("使用白名单内本地文件: {}", canonical);
                        return canonical;
                    }
                    log.warn("本地文件不在白名单内，改走下载: {}", filePath);
                }
            }

            // 白名单内已存在同 md5 文件：直接复用（md5 相同=内容相同，避免 Windows 文件占用导致重写失败）
            File cached = new File(allowedBaseDir + File.separator + fileMd5 + ".pdf");
            if (cached.exists() && cached.isFile() && cached.length() > 0) {
                log.info("白名单内已存在同 md5 文件，直接复用: {}", cached.getCanonicalPath());
                return cached.getCanonicalPath();
            }

            // 远程 URL：下载到 allowed-base-dir
            Files.createDirectories(Path.of(allowedBaseDir));
            String target = allowedBaseDir + File.separator + fileMd5 + ".pdf";
            // 先清理残留文件（Windows 上已存在文件被占用时 TRUNCATE 会失败，删除后重新写入）
            try {
                Files.deleteIfExists(Path.of(target));
            } catch (Exception cleanupEx) {
                log.warn("清理残留文件失败（可能被占用），继续尝试下载: {}", target, cleanupEx);
            }
            try (InputStream in = openRemoteStream(filePath);
                 OutputStream out = Files.newOutputStream(Path.of(target))) {
                in.transferTo(out);
            }
            log.info("文件已下载到白名单目录: {}", target);
            return target;
        } catch (Exception e) {
            log.error("ensureLocalFile 失败，filePath: {}", filePath, e);
            return null;
        }
    }

    /**
     * 打开远程输入流（HTTP GET，30s 连接 / 180s 读取超时）
     */
    private InputStream openRemoteStream(String urlString) throws IOException {
        URL url = new URL(urlString);
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        connection.setRequestMethod("GET");
        connection.setConnectTimeout(30000);
        connection.setReadTimeout(180000);
        connection.setRequestProperty("User-Agent", "FinSight-FileProcessor/1.0");
        int responseCode = connection.getResponseCode();
        if (responseCode == HttpURLConnection.HTTP_OK) {
            return connection.getInputStream();
        }
        if (responseCode == HttpURLConnection.HTTP_FORBIDDEN) {
            throw new IOException("Access forbidden - the presigned URL may have expired");
        }
        throw new IOException(String.format("Failed to download file, HTTP response code: %d", responseCode));
    }
}
