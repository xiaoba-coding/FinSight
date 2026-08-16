package com.yizhaoqi.smartpai.service;

import com.yizhaoqi.smartpai.model.DocumentVector;
import com.yizhaoqi.smartpai.repository.DocumentVectorRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;

/**
 * Chunk 分页加载器（阶段5 平台层）
 *
 * 大文件（如 1.2 万 chunk）一次性 findAll 会占用大量内存且阻塞 MySQL；
 * 分页（默认 500/页）拉取，供 VectorizationConsumer 逐页处理，内存有界。
 */
@Component
public class ChunkPageLoader {

    private static final Logger logger = LoggerFactory.getLogger(ChunkPageLoader.class);

    private final DocumentVectorRepository documentVectorRepository;

    public ChunkPageLoader(DocumentVectorRepository documentVectorRepository) {
        this.documentVectorRepository = documentVectorRepository;
    }

    /** 分页遍历某文件全部非扫描 chunk，逐页回调处理（有界内存） */
    public <T> List<T> loadAll(String fileMd5, int pageSize,
                               java.util.function.Function<List<DocumentVector>, List<T>> pageProcessor) {
        List<T> acc = new ArrayList<>();
        long total = documentVectorRepository.countByFileMd5(fileMd5);
        if (total == 0) {
            return acc;
        }
        int pages = (int) Math.ceil((double) total / pageSize);
        for (int p = 0; p < pages; p++) {
            Page<DocumentVector> page = documentVectorRepository.findByFileMd5(
                    fileMd5, PageRequest.of(p, pageSize));
            List<DocumentVector> chunks = page.getContent().stream()
                    .filter(v -> !v.isScanned())
                    .toList();
            if (chunks.isEmpty()) {
                continue;
            }
            List<T> out = pageProcessor.apply(chunks);
            if (out != null) {
                acc.addAll(out);
            }
        }
        logger.debug("ChunkPageLoader 分页完成: fileMd5={}, total={}, pages={}", fileMd5, total, pages);
        return acc;
    }
}
