package com.yizhaoqi.smartpai.service;

import com.yizhaoqi.smartpai.model.DocumentVector;
import com.yizhaoqi.smartpai.model.ParseBlock;
import com.yizhaoqi.smartpai.model.ParseResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.List;
import java.util.regex.Pattern;

/**
 * 层级分块器（FinSight RAG 唯一分块实现）
 *
 * 策略：
 * 1. 标题栈：标题块（headingPath 非空）自身成父块并入栈；非标题块只读栈顶作为父块；
 * 2. 表格块（blockType=table）以 tableMarkdown 整体入库，不切分；
 * 3. 正文块按句子边界切分，chunkSize=512 字符、重叠滑窗 overlap（15%）；
 * 4. header/footer 块剔除；
 * 5. 入库顺序按 (pageNo, bbox.y0, bbox.x0) 排序。
 *
 * 设计依据：docs/design/02-java-parse-chunk.md；契约：docs/00-索引.md 裁决表。
 */
@Component
public class HierarchicalChunker {

    private static final Logger logger = LoggerFactory.getLogger(HierarchicalChunker.class);

    /** 标题栈元素：level（层级）+ chunkId（父块id）+ headingPath（标题路径） */
    private record StackEntry(int level, int chunkId, String headingPath) {
    }

    /** 章节标题模式：第X[章节部分篇] */
    private static final Pattern LEVEL1_PATTERN = Pattern.compile("^第[一二三四五六七八九十百0-9]+[章节部分篇]");
    /** 中文括号编号：（一） */
    private static final Pattern LEVEL2_PAREN_PATTERN = Pattern.compile("^（[一二三四五六七八九十0-9]+）");
    /** 数字层级：1.1 */
    private static final Pattern LEVEL2_NUM_PATTERN = Pattern.compile("^\\d+\\.\\d+");
    /** 数字编号：1、 */
    private static final Pattern LEVEL1_NUM_PATTERN = Pattern.compile("^\\d+、");

    @Value("${file.parsing.chunk-size:512}")
    private int chunkSize;

    @Value("${file.parsing.overlap-ratio:0.15}")
    private double overlapRatio;

    /**
     * 对解析结果执行层级分块，返回入库用的 DocumentVector 列表
     *
     * @param result  Python 解析结果（已通过契约校验）
     * @param fileMd5 文件 MD5
     * @param userId  上传用户 ID
     * @param orgTag  组织标签
     * @param isPublic 是否公开
     * @return 分块列表（chunkId 从 1 递增，已按版面排序）
     */
    public List<DocumentVector> chunk(ParseResult result, String fileMd5,
                                      String userId, String orgTag, boolean isPublic) {
        List<DocumentVector> out = new ArrayList<>();
        if (result == null || result.getBlocks() == null || result.getBlocks().isEmpty()) {
            logger.warn("解析结果为空，跳过分块，fileMd5: {}", fileMd5);
            return out;
        }

        // 标题栈：栈顶为当前所在章节
        Deque<StackEntry> stack = new ArrayDeque<>();
        int chunkIdSeq = 1;

        // 按 (pageNo, bbox.y0, bbox.x0) 排序，保证版面阅读顺序
        List<ParseBlock> sorted = new ArrayList<>(result.getBlocks());
        sorted.sort(Comparator
                .comparing((ParseBlock b) -> b.getPageNo() == null ? 0 : b.getPageNo())
                .thenComparing(b -> b.getBbox() == null ? 0.0 : b.getBbox().getY0())
                .thenComparing(b -> b.getBbox() == null ? 0.0 : b.getBbox().getX0()));

        for (ParseBlock block : sorted) {
            // 1. 页眉页脚剔除
            if (isHeaderOrFooter(block)) {
                continue;
            }

            // 2. 标题块：自身成父块并入栈（回填仅在 push 处发生）
            if (hasHeadingPath(block)) {
                int level = levelOf(block.getHeadingPath());
                // 同级或更浅的标题弹出，防止串层
                while (!stack.isEmpty() && stack.peek().level() >= level) {
                    stack.pop();
                }
                Integer parentId = stack.isEmpty() ? null : stack.peek().chunkId();

                DocumentVector headerVector = toVector(block, fileMd5, userId, orgTag, isPublic,
                        block.getHeadingPath(), parentId, chunkIdSeq++);
                out.add(headerVector);
                stack.push(new StackEntry(level, headerVector.getChunkId(), block.getHeadingPath()));
                continue;
            }

            // 3. 非标题块：只读栈顶作为父块（不动栈）
            Integer parentId = stack.isEmpty() ? null : stack.peek().chunkId();
            String headingPath = stack.isEmpty() ? "" : stack.peek().headingPath();

            // 4. 表格块整体入库，不切分
            if ("table".equalsIgnoreCase(block.getBlockType())) {
                DocumentVector tableVector = toVector(block, fileMd5, userId, orgTag, isPublic,
                        headingPath, parentId, chunkIdSeq++);
                if (tableVector.getTextContent() != null && !tableVector.getTextContent().isBlank()) {
                    out.add(tableVector);
                } else {
                    logger.warn("表格块文本为空，跳过，blockId: {}", block.getBlockId());
                }
                continue;
            }

            // 5. 正文块：句子边界 + 重叠滑窗切分
            String text = block.getText() == null ? "" : block.getText();
            if (text.isBlank()) {
                continue;
            }
            int overlap = Math.max(1, (int) (chunkSize * overlapRatio));
            List<String> pieces = splitWithOverlap(text, chunkSize, overlap);
            for (String piece : pieces) {
                DocumentVector v = toVector(block, fileMd5, userId, orgTag, isPublic,
                        headingPath, parentId, chunkIdSeq++);
                v.setTextContent(piece);
                out.add(v);
            }
        }

        logger.info("层级分块完成，fileMd5: {}, 标题块+正文块+表格块总数: {}", fileMd5, out.size());
        return out;
    }

    /**
     * 判断块是否为页眉页脚（直接剔除）
     */
    private boolean isHeaderOrFooter(ParseBlock block) {
        return "header".equalsIgnoreCase(block.getBlockType())
                || "footer".equalsIgnoreCase(block.getBlockType());
    }

    /**
     * 判断块是否为标题块（headingPath 非空）
     */
    private boolean hasHeadingPath(ParseBlock block) {
        return block.getHeadingPath() != null && !block.getHeadingPath().isBlank();
    }

    /**
     * 计算标题层级：仅对 headingPath 非空的末段生效
     * - 第X[章节部分篇] / X、 → 1
     * - （X） / X.Y → 2
     * - 其余 → 3（更深层级）
     */
    private int levelOf(String headingPath) {
        String last = headingPath;
        int slash = headingPath.lastIndexOf('/');
        if (slash >= 0 && slash < headingPath.length() - 1) {
            last = headingPath.substring(slash + 1);
        }
        if (LEVEL1_PATTERN.matcher(last).find() || LEVEL1_NUM_PATTERN.matcher(last).find()) {
            return 1;
        }
        if (LEVEL2_PAREN_PATTERN.matcher(last).find() || LEVEL2_NUM_PATTERN.matcher(last).find()) {
            return 2;
        }
        return 3;
    }

    /**
     * 构建 DocumentVector（公共字段），textContent 由调用方按块类型填充
     */
    private DocumentVector toVector(ParseBlock block, String fileMd5, String userId,
                                    String orgTag, boolean isPublic, String headingPath,
                                    Integer parentChunkId, int chunkId) {
        DocumentVector v = new DocumentVector();
        v.setFileMd5(fileMd5);
        v.setChunkId(chunkId);
        v.setUserId(userId);
        v.setOrgTag(orgTag);
        v.setPublic(isPublic);
        v.setBlockType(block.getBlockType());
        v.setHeadingPath(headingPath);
        v.setPageNo(block.getPageNo());
        v.setParentChunkId(parentChunkId);
        if (block.getBbox() != null) {
            v.setBboxX0(block.getBbox().getX0());
            v.setBboxY0(block.getBbox().getY0());
            v.setBboxX1(block.getBbox().getX1());
            v.setBboxY1(block.getBbox().getY1());
        }
        // 表格块以 tableMarkdown 为正文
        if ("table".equalsIgnoreCase(block.getBlockType())) {
            v.setTextContent(block.getTableMarkdown());
            v.setTableMarkdown(block.getTableMarkdown());
        } else {
            v.setTextContent(block.getText());
        }
        return v;
    }

    /**
     * 按句子边界切分文本，贪心组装 chunk，相邻 chunk 重叠 overlap 字符
     *
     * @param text      正文文本
     * @param chunkSize 单块最大字符数
     * @param overlap   相邻块重叠字符数
     * @return 切分后的文本块列表
     */
    private List<String> splitWithOverlap(String text, int chunkSize, int overlap) {
        List<String> chunks = new ArrayList<>();

        // 按句子边界切分（中文。！？； 与英文.!?;）
        String[] sentences = text.split("(?<=[。！？；])|(?<=[.!?;])\\s+");

        StringBuilder current = new StringBuilder();
        for (String sentence : sentences) {
            if (sentence.isBlank()) {
                continue;
            }
            // 超长单句：按字符硬切（不重叠，避免无限循环）
            if (sentence.length() > chunkSize) {
                if (current.length() > 0) {
                    chunks.add(current.toString());
                    current = new StringBuilder();
                }
                chunks.addAll(hardSplit(sentence, chunkSize));
                continue;
            }
            // 超过 chunkSize：保存当前块，并用其尾部 overlap 字符作为下块前缀（重叠滑窗）
            if (current.length() + sentence.length() > chunkSize && current.length() > 0) {
                chunks.add(current.toString());
                String tail = current.length() > overlap
                        ? current.substring(current.length() - overlap)
                        : current.toString();
                current = new StringBuilder(tail);
            }
            current.append(sentence);
        }
        if (current.length() > 0) {
            chunks.add(current.toString());
        }
        return chunks;
    }

    /**
     * 超长句子按字符硬切
     */
    private List<String> hardSplit(String sentence, int chunkSize) {
        List<String> pieces = new ArrayList<>();
        for (int i = 0; i < sentence.length(); i += chunkSize) {
            pieces.add(sentence.substring(i, Math.min(i + chunkSize, sentence.length())));
        }
        return pieces;
    }
}
