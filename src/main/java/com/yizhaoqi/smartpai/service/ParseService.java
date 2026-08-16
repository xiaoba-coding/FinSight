package com.yizhaoqi.smartpai.service;

import com.yizhaoqi.smartpai.model.DocumentVector;
import com.yizhaoqi.smartpai.model.ParseResult;
import com.yizhaoqi.smartpai.repository.DocumentVectorRepository;
import org.apache.tika.exception.TikaException;
import org.apache.tika.metadata.Metadata;
import org.apache.tika.parser.ParseContext;
import org.apache.tika.parser.AutoDetectParser;
import org.apache.tika.sax.BodyContentHandler;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.xml.sax.SAXException;

import java.io.*;
import java.util.ArrayList;
import java.util.List;
import com.hankcs.hanlp.seg.common.Term;
import com.hankcs.hanlp.tokenizer.StandardTokenizer;

/**
 * 文档解析服务（FinSight RAG 主链路）
 *
 * 主链路：调用 Python 解析微服务(8801 /parse) 获取结构化块 → {@link HierarchicalChunker} 层级分块 → 落库。
 * 降级链路：Python 服务 5xx/超时（{@link com.yizhaoqi.smartpai.exception.PythonParseException}）重试后
 * 仍失败时，降级为 Apache Tika 纯文本流式解析（headingPath 全空、blockType=paragraph）。
 *
 * 异常约定：
 * - PythonParseBadRequestException / ParseContractException 不在此处理，向上抛出直达 Kafka 死信；
 * - 扫描件 OCR 不可用（scanned=true 且 blocks 空）落占位块并标记 scanned，由消费者跳过向量化。
 */
@Service
public class ParseService {

    private static final Logger logger = LoggerFactory.getLogger(ParseService.class);

    /** 解析结果封装：ok=是否成功解析；scannedOnly=是否仅扫描占位；chunkCount=分块数 */
    public record ParseOutcome(boolean ok, boolean scannedOnly, int chunkCount, String message) {
        /** 正常解析完成 */
        public static ParseOutcome ok(int chunkCount) {
            return new ParseOutcome(true, false, chunkCount, null);
        }

        /** 扫描件 OCR 不可用，仅落占位块（跳过向量化） */
        public static ParseOutcome scannedOnly(String sourceFile) {
            return new ParseOutcome(true, true, 1, "扫描件OCR不可用，待人工核验:" + sourceFile);
        }

        /** Tika 降级解析完成 */
        public static ParseOutcome fallback(int chunkCount) {
            return new ParseOutcome(true, false, chunkCount, "Tika降级解析");
        }
    }

    @Autowired
    private DocumentVectorRepository documentVectorRepository;

    @Autowired
    private PythonParseClient pythonParseClient;

    @Autowired
    private HierarchicalChunker hierarchicalChunker;

    @Value("${file.parsing.chunk-size}")
    private int chunkSize;

    @Value("${file.parsing.parent-chunk-size:1048576}")
    private int parentChunkSize;

    @Value("${file.parsing.buffer-size:8192}")
    private int bufferSize;

    @Value("${file.parsing.max-memory-threshold:0.8}")
    private double maxMemoryThreshold;

    public ParseService() {
        // 无需初始化，StandardTokenizer是静态方法
    }

    /**
     * 主链路：解析本地 PDF 文件并分块入库（FinSight 新入口）
     *
     * @param fileMd5  文件 MD5（幂等键，先删后插）
     * @param filePath 本地文件绝对路径（须位于 allowed-base-dir 白名单内）
     * @param userId   上传用户 ID
     * @param orgTag   组织标签
     * @param isPublic 是否公开
     * @return 解析结果封装
     */
    public ParseOutcome parseAndSave(String fileMd5, String filePath,
                                     String userId, String orgTag, boolean isPublic) {
        logger.info("开始解析文件，fileMd5: {}, filePath: {}, userId: {}", fileMd5, filePath, userId);

        // 幂等：先删除旧分块，配合 (fileMd5,chunkId) 唯一索引收敛半批残留
        documentVectorRepository.deleteByFileMd5(fileMd5);

        ParseResult result;
        try {
            // 主链路：Python 结构化解析（内部已对 5xx/超时重试 1 次）
            result = pythonParseClient.parsePdf(fileMd5, filePath);
        } catch (com.yizhaoqi.smartpai.exception.PythonParseException e) {
            // 降级：Tika 纯文本解析（不丢任务）
            logger.warn("Python解析失败，降级Tika解析，fileMd5: {}", fileMd5, e);
            return tikaFallback(fileMd5, filePath, userId, orgTag, isPublic);
        }
        // PythonParseBadRequestException / ParseContractException 向上抛出（Kafka 死信，不降级）

        // 扫描件 OCR 不可用：落占位块，跳过向量化
        if (Boolean.TRUE.equals(result.getScanned())
                && (result.getBlocks() == null || result.getBlocks().isEmpty())) {
            logger.warn("扫描件OCR不可用，落占位块，fileMd5: {}, ocrError: {}", fileMd5, result.getOcrError());
            DocumentVector placeholder = new DocumentVector();
            placeholder.setFileMd5(fileMd5);
            placeholder.setChunkId(1);
            placeholder.setTextContent("扫描件OCR不可用，待人工核验:" + result.getSourceFile());
            placeholder.setUserId(userId);
            placeholder.setOrgTag(orgTag);
            placeholder.setPublic(isPublic);
            placeholder.setBlockType("paragraph");
            placeholder.setHeadingPath("");
            placeholder.setScanned(true);
            placeholder.setOcrConfidence(result.getOcrConfidence());
            documentVectorRepository.save(placeholder);
            return ParseOutcome.scannedOnly(result.getSourceFile());
        }

        // 层级分块 + 落库
        List<DocumentVector> vectors = hierarchicalChunker.chunk(result, fileMd5, userId, orgTag, isPublic);
        documentVectorRepository.saveAll(vectors);
        logger.info("解析并分块入库完成，fileMd5: {}, 分块数: {}", fileMd5, vectors.size());
        return ParseOutcome.ok(vectors.size());
    }

    /**
     * Tika 降级解析：以纯文本流式方式解析，分块并保存（headingPath 全空、blockType=paragraph）
     */
    private ParseOutcome tikaFallback(String fileMd5, String filePath,
                                      String userId, String orgTag, boolean isPublic) {
        try (InputStream fileStream = new FileInputStream(filePath)) {
            parseAndSaveTika(fileMd5, fileStream, userId, orgTag, isPublic);
            List<DocumentVector> count = documentVectorRepository.findByFileMd5(fileMd5);
            return ParseOutcome.fallback(count.size());
        } catch (IOException | TikaException e) {
            logger.error("Tika降级解析失败，fileMd5: {}", fileMd5, e);
            throw new RuntimeException("Tika降级解析失败", e);
        }
    }

    /**
     * 兼容旧版本的无用户信息解析方法（仅供历史调用方）
     */
    @Deprecated
    public void parseAndSave(String fileMd5, InputStream fileStream) throws IOException, TikaException {
        parseAndSaveTika(fileMd5, fileStream, "unknown", "DEFAULT", false);
    }

    /**
     * Tika 流式解析并入库（降级通道）：
     * 采用"父文档-子切片"策略避免 OOM；分块默认 blockType=paragraph、headingPath=""。
     *
     * @param fileMd5    文件的MD5哈希值，用于唯一标识文件
     * @param fileStream 文件输入流，用于读取文件内容
     * @param userId     上传用户ID
     * @param orgTag     组织标签
     * @param isPublic   是否公开
     */
    public void parseAndSaveTika(String fileMd5, InputStream fileStream,
                                 String userId, String orgTag, boolean isPublic) throws IOException, TikaException {
        logger.info("Tika降级解析文件，fileMd5: {}, userId: {}, orgTag: {}", fileMd5, userId, orgTag);

        checkMemoryThreshold();

        try (BufferedInputStream bufferedStream = new BufferedInputStream(fileStream, bufferSize)) {
            StreamingContentHandler handler = new StreamingContentHandler(fileMd5, userId, orgTag, isPublic);
            Metadata metadata = new Metadata();
            ParseContext context = new ParseContext();
            AutoDetectParser parser = new AutoDetectParser();
            parser.parse(bufferedStream, handler, metadata, context);
            logger.info("Tika解析和入库完成，fileMd5: {}", fileMd5);
        } catch (SAXException e) {
            logger.error("Tika文档解析失败，fileMd5: {}", fileMd5, e);
            throw new RuntimeException("文档解析失败", e);
        }
    }

    private void checkMemoryThreshold() {
        Runtime runtime = Runtime.getRuntime();
        long maxMemory = runtime.maxMemory();
        long totalMemory = runtime.totalMemory();
        long freeMemory = runtime.freeMemory();
        long usedMemory = totalMemory - freeMemory;

        double memoryUsage = (double) usedMemory / maxMemory;

        if (memoryUsage > maxMemoryThreshold) {
            logger.warn("内存使用率过高: {:.2f}%, 触发垃圾回收", memoryUsage * 100);
            System.gc();

            usedMemory = runtime.totalMemory() - runtime.freeMemory();
            memoryUsage = (double) usedMemory / maxMemory;

            if (memoryUsage > maxMemoryThreshold) {
                throw new RuntimeException("内存不足，无法处理大文件。当前使用率: "
                        + String.format("%.2f%%", memoryUsage * 100));
            }
        }
    }

    /**
     * Tika 流式内容处理器（降级通道）：父块缓冲 + 子切片保存
     */
    private class StreamingContentHandler extends BodyContentHandler {
        private final StringBuilder buffer = new StringBuilder();
        private final String fileMd5;
        private final String userId;
        private final String orgTag;
        private final boolean isPublic;
        private int savedChunkCount = 0;

        public StreamingContentHandler(String fileMd5, String userId, String orgTag, boolean isPublic) {
            super(-1);
            this.fileMd5 = fileMd5;
            this.userId = userId;
            this.orgTag = orgTag;
            this.isPublic = isPublic;
        }

        @Override
        public void characters(char[] ch, int start, int length) {
            buffer.append(ch, start, length);
            if (buffer.length() >= parentChunkSize) {
                processParentChunk();
            }
        }

        @Override
        public void endDocument() {
            if (buffer.length() > 0) {
                processParentChunk();
            }
        }

        private void processParentChunk() {
            String parentChunkText = buffer.toString();
            List<String> childChunks = ParseService.this.splitTextIntoChunksWithSemantics(parentChunkText, chunkSize);
            this.savedChunkCount = ParseService.this.saveChildChunks(
                    fileMd5, childChunks, userId, orgTag, isPublic, this.savedChunkCount);
            buffer.setLength(0);
        }
    }

    /**
     * 保存 Tika 降级解析的子切片（默认 blockType=paragraph、headingPath=""、scanned=false）
     */
    private int saveChildChunks(String fileMd5, List<String> chunks,
                                String userId, String orgTag, boolean isPublic, int startingChunkId) {
        int currentChunkId = startingChunkId;
        for (String chunk : chunks) {
            currentChunkId++;
            var vector = new DocumentVector();
            vector.setFileMd5(fileMd5);
            vector.setChunkId(currentChunkId);
            vector.setTextContent(chunk);
            vector.setUserId(userId);
            vector.setOrgTag(orgTag);
            vector.setPublic(isPublic);
            vector.setBlockType("paragraph");
            vector.setHeadingPath("");
            vector.setScanned(false);
            documentVectorRepository.save(vector);
        }
        logger.info("Tika降级保存 {} 个子切片到数据库", chunks.size());
        return currentChunkId;
    }

    /**
     * 智能文本分割，保持语义完整性（Tika 降级通道沿用）
     */
    private List<String> splitTextIntoChunksWithSemantics(String text, int chunkSize) {
        List<String> chunks = new ArrayList<>();
        String[] paragraphs = text.split("\n\n+");
        StringBuilder currentChunk = new StringBuilder();

        for (String paragraph : paragraphs) {
            if (paragraph.length() > chunkSize) {
                if (currentChunk.length() > 0) {
                    chunks.add(currentChunk.toString().trim());
                    currentChunk = new StringBuilder();
                }
                chunks.addAll(splitLongParagraph(paragraph, chunkSize));
            } else if (currentChunk.length() + paragraph.length() > chunkSize) {
                if (currentChunk.length() > 0) {
                    chunks.add(currentChunk.toString().trim());
                }
                currentChunk = new StringBuilder(paragraph);
            } else {
                if (currentChunk.length() > 0) {
                    currentChunk.append("\n\n");
                }
                currentChunk.append(paragraph);
            }
        }

        if (currentChunk.length() > 0) {
            chunks.add(currentChunk.toString().trim());
        }
        return chunks;
    }

    /**
     * 分割长段落，按句子边界（Tika 降级通道沿用）
     */
    private List<String> splitLongParagraph(String paragraph, int chunkSize) {
        List<String> chunks = new ArrayList<>();
        String[] sentences = paragraph.split("(?<=[。！？；])|(?<=[.!?;])\\s+");
        StringBuilder currentChunk = new StringBuilder();

        for (String sentence : sentences) {
            if (currentChunk.length() + sentence.length() > chunkSize) {
                if (currentChunk.length() > 0) {
                    chunks.add(currentChunk.toString().trim());
                    currentChunk = new StringBuilder();
                }
                if (sentence.length() > chunkSize) {
                    chunks.addAll(splitLongSentence(sentence, chunkSize));
                } else {
                    currentChunk.append(sentence);
                }
            } else {
                currentChunk.append(sentence);
            }
        }

        if (currentChunk.length() > 0) {
            chunks.add(currentChunk.toString().trim());
        }
        return chunks;
    }

    /**
     * 使用HanLP智能分割超长句子（Tika 降级通道沿用）
     */
    private List<String> splitLongSentence(String sentence, int chunkSize) {
        List<String> chunks = new ArrayList<>();
        try {
            List<Term> termList = StandardTokenizer.segment(sentence);
            StringBuilder currentChunk = new StringBuilder();
            for (Term term : termList) {
                String word = term.word;
                if (currentChunk.length() + word.length() > chunkSize && !currentChunk.isEmpty()) {
                    chunks.add(currentChunk.toString());
                    currentChunk = new StringBuilder();
                }
                currentChunk.append(word);
            }
            if (!currentChunk.isEmpty()) {
                chunks.add(currentChunk.toString());
            }
        } catch (Exception e) {
            logger.warn("HanLP分词异常: {}, 使用字符分割作为备用方案", e.getMessage());
            chunks = splitByCharacters(sentence, chunkSize);
        }
        return chunks;
    }

    /**
     * 备用方案：按字符分割（Tika 降级通道沿用）
     */
    private List<String> splitByCharacters(String sentence, int chunkSize) {
        List<String> chunks = new ArrayList<>();
        StringBuilder currentChunk = new StringBuilder();
        for (int i = 0; i < sentence.length(); i++) {
            char c = sentence.charAt(i);
            if (currentChunk.length() + 1 > chunkSize && !currentChunk.isEmpty()) {
                chunks.add(currentChunk.toString());
                currentChunk = new StringBuilder();
            }
            currentChunk.append(c);
        }
        if (!currentChunk.isEmpty()) {
            chunks.add(currentChunk.toString());
        }
        return chunks;
    }
}
