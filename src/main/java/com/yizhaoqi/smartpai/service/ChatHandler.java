package com.yizhaoqi.smartpai.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.yizhaoqi.smartpai.client.DeepSeekClient;
import com.yizhaoqi.smartpai.entity.SearchResult;
import com.yizhaoqi.smartpai.service.calc.CalcIntent;
import com.yizhaoqi.smartpai.service.calc.CalcRequest;
import com.yizhaoqi.smartpai.service.calc.CalcResult;
import com.yizhaoqi.smartpai.service.calc.CalcService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import java.time.Duration;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 聊天处理服务（模块06，FinSight 改造）
 *
 * 链路：processMessage → 意图分流（CalcService.classify，分类恒一次）
 * - CALC 分支：检索证据 → CalcService 沙箱计算（LLM 仅生成程序）→ WS calc 事件（result+steps）→ completion
 * - QA 分支：检索 → 证据上下文（含引用溯源）→ DeepSeek 流式 → WS citation/completion 事件
 *
 * WS 事件定序（主控裁决 #6）：start(assistant push 后) → status → chunk/citation/calc → completion/error。
 * 对话历史升级为 Map&lt;String,Object&gt;，calc 条目含 result/unit/steps/program（兼容旧 String 条目）。
 */
@Service
public class ChatHandler {

    private static final Logger logger = LoggerFactory.getLogger(ChatHandler.class);
    private final RedisTemplate<String, String> redisTemplate;
    private final HybridSearchService searchService;
    private final DeepSeekClient deepSeekClient;
    private final CalcService calcService;
    private final ObjectMapper objectMapper;

    /** 每个会话的完整响应累积器 */
    private final Map<String, StringBuilder> responseBuilders = new ConcurrentHashMap<>();
    /** 响应完成状态 */
    private final Map<String, CompletableFuture<String>> responseFutures = new ConcurrentHashMap<>();
    /** 停止标志 */
    private final Map<String, Boolean> stopFlags = new ConcurrentHashMap<>();

    public ChatHandler(RedisTemplate<String, String> redisTemplate,
                       HybridSearchService searchService,
                       DeepSeekClient deepSeekClient,
                       CalcService calcService) {
        this.redisTemplate = redisTemplate;
        this.searchService = searchService;
        this.deepSeekClient = deepSeekClient;
        this.calcService = calcService;
        this.objectMapper = new ObjectMapper();
    }

    /**
     * 处理 WebSocket 聊天消息（意图分流入口）
     */
    public void processMessage(String userId, String userMessage, WebSocketSession session) {
        logger.info("开始处理消息，用户ID: {}, 会话ID: {}", userId, session.getId());
        try {
            String conversationId = getOrCreateConversationId(userId);
            String msgId = UUID.randomUUID().toString();

            // 意图分流：确定性计算 or 普通问答（分类次数恒 1）
            CalcIntent intent = calcService.classify(userMessage);
            logger.info("意图分类结果: {}，问题: {}", intent, userMessage);

            if (intent == CalcIntent.CALC) {
                handleCalc(userId, userMessage, conversationId, msgId, session);
            } else {
                handleQa(userId, userMessage, conversationId, msgId, session);
            }
        } catch (Exception e) {
            logger.error("处理消息错误: {}", e.getMessage(), e);
            handleError(session, e);
            responseBuilders.remove(session.getId());
        }
    }

    // ------------------------------------------------------------------
    // CALC 分支（确定性计算）
    // ------------------------------------------------------------------

    /**
     * 计算分支：检索证据 → 沙箱计算 → WS calc 事件 → completion
     */
    private void handleCalc(String userId, String userMessage, String conversationId,
                            String msgId, WebSocketSession session) {
        try {
            // 1. 检索证据：通用检索优先；无表格块时切换表格专用检索（计算需要财务表格）
            List<SearchResult> evidences = searchService.searchWithPermission(userMessage, userId, 5);
            boolean hasTable = evidences.stream()
                    .anyMatch(r -> "table".equalsIgnoreCase(r.getBlockType()));
            if (!hasTable) {
                logger.info("通用检索无表格块，切换表格专用检索: {}", userMessage);
                evidences = searchService.searchTablesWithPermission(userMessage, userId, 10);
            }

            // 2. 发送 status 提示（渐进反馈）
            sendEvent(session, Map.of("type", "status", "message", "正在精确计算，请稍候..."));

            // 3. 指代重写：问题含指代词且历史有 calc 条目 → 补全程序后直接执行
            CalcResult result;
            if (hasPronoun(userMessage)) {
                List<Map<String, Object>> history = getConversationHistory(conversationId);
                List<Map<String, Object>> prevProgram = findLastCalcProgram(history);
                if (prevProgram != null && !prevProgram.isEmpty()) {
                    List<Map<String, Object>> rewritten =
                            calcService.rewriteProgram(userMessage, prevProgram);
                    if (rewritten != null) {
                        result = calcService.executeProgram(rewritten, evidences);
                    } else {
                        result = CalcResult.failure("指代重写失败，无法确定性计算");
                    }
                } else {
                    result = calcService.calculate(new CalcRequest(userMessage, evidences));
                }
            } else {
                result = calcService.calculate(new CalcRequest(userMessage, evidences));
            }

            // 4. 发送 calc 事件（result + process_steps，四端统一 [{step,value,unit}]）
            //    用 LinkedHashMap（Map.of 不允许 null 值，result.value() 在失败时可能为 null）
            Map<String, Object> calcEvent = new LinkedHashMap<>();
            calcEvent.put("type", "calc");
            calcEvent.put("msgId", msgId);
            calcEvent.put("calculable", result.isCalculable());
            calcEvent.put("result", result.value());
            calcEvent.put("unit", result.unit() == null ? "" : result.unit());
            calcEvent.put("steps", result.processSteps() == null ? List.of() : result.processSteps());
            calcEvent.put("message", result.message() == null ? "" : result.message());
            sendEvent(session, calcEvent);

            // 5. 更新对话历史（calc 条目）
            updateConversationHistory(conversationId, userMessage, result, null, null);

            // 6. 完成通知
            sendCompletionNotification(session);
        } catch (Exception e) {
            logger.error("计算分支失败: {}", e.getMessage(), e);
            handleError(session, e);
        }
    }

    // ------------------------------------------------------------------
    // QA 分支（RAG 生成）
    // ------------------------------------------------------------------

    /**
     * QA 分支：检索 → 证据上下文（引用溯源）→ DeepSeek 流式 → citation/completion
     */
    private void handleQa(String userId, String userMessage, String conversationId,
                          String msgId, WebSocketSession session) {
        try {
            // 1. 获取对话历史（仅 role/content 用于 LLM）
            List<Map<String, Object>> history = getConversationHistory(conversationId);
            List<Map<String, String>> llmHistory = toLlmHistory(history);

            // 2. 带权限检索（top5）
            List<SearchResult> searchResults = searchService.searchWithPermission(userMessage, userId, 5);

            // 3. 构建上下文（引用溯源标注）
            String context = buildContext(searchResults);

            // 4. 发送 start 帧（assistant 消息 push 前由前端处理，这里仅记录 msgId）
            sendEvent(session, Map.of("type", "start", "msgId", msgId));

            // 5. 流式调用 DeepSeek
            responseBuilders.put(session.getId(), new StringBuilder());
            deepSeekClient.streamResponse(userMessage, context, llmHistory,
                    chunk -> {
                        StringBuilder builder = responseBuilders.get(session.getId());
                        if (builder != null) {
                            builder.append(chunk);
                        }
                        sendResponseChunk(session, chunk);
                    },
                    error -> {
                        handleError(session, error);
                        sendCompletionNotification(session);
                        responseBuilders.remove(session.getId());
                    });

            // 6. 后台任务：检测流式完成 → 发送 citation 事件 + completion + 更新历史
            new Thread(() -> waitForCompletion(userId, userMessage, searchResults,
                    conversationId, msgId, session)).start();
        } catch (Exception e) {
            logger.error("QA 分支失败: {}", e.getMessage(), e);
            handleError(session, e);
            responseBuilders.remove(session.getId());
        }
    }

    /**
     * 等待流式响应完成，随后发送引用溯源事件并归档历史
     */
    private void waitForCompletion(String userId, String userMessage, List<SearchResult> searchResults,
                                   String conversationId, String msgId, WebSocketSession session) {
        try {
            // 等待响应稳定（2s 无新内容视为完成，最长 40s）
            for (int i = 0; i < 8; i++) {
                Thread.sleep(5000);
                StringBuilder builder = responseBuilders.get(session.getId());
                if (builder == null) {
                    return; // 已清理（错误路径）
                }
                int len = builder.length();
                Thread.sleep(2000);
                if (builder.length() == len) {
                    break;
                }
            }
            StringBuilder builder = responseBuilders.get(session.getId());
            if (builder == null) {
                return;
            }
            String completeResponse = builder.toString();

            // 先归档回答与引用，再通知前端。避免 citation 刚显示就刷新时读到未持久化的旧历史。
            List<Map<String, Object>> citations = buildCitations(searchResults);
            updateConversationHistory(conversationId, userMessage, completeResponse, null, citations);

            // 发送引用溯源事件（citations：chunkId 去重、score 降序、上限 5）
            sendEvent(session, Map.of("type", "citation", "msgId", msgId, "citations", citations));

            // 完成通知
            sendCompletionNotification(session);

            responseBuilders.remove(session.getId());
            responseFutures.remove(session.getId());
            logger.info("QA 响应完成，用户ID: {}", userId);
        } catch (Exception e) {
            logger.error("等待响应完成时出错: {}", e.getMessage(), e);
            responseBuilders.remove(session.getId());
        }
    }

    // ------------------------------------------------------------------
    // 引用溯源
    // ------------------------------------------------------------------

    /**
     * 构建引用溯源列表（chunkId 去重、score 降序、上限 5，含 snippet≤200 与 hitTerms）
     */
    private List<Map<String, Object>> buildCitations(List<SearchResult> results) {
        List<Map<String, Object>> citations = new ArrayList<>();
        if (results == null) {
            return citations;
        }
        Set<Integer> seen = new HashSet<>();
        for (SearchResult r : results) {
            if (r.getChunkId() == null || seen.contains(r.getChunkId())) {
                continue;
            }
            seen.add(r.getChunkId());
            String snippet = r.getTextContent();
            if (snippet != null && snippet.length() > 200) {
                snippet = snippet.substring(0, 200);
            }
            Map<String, Object> c = new LinkedHashMap<>();
            c.put("chunkId", r.getChunkId());
            c.put("fileMd5", r.getFileMd5());
            c.put("fileName", r.getFileName());
            c.put("pageNo", r.getPageNo());
            c.put("headingPath", r.getHeadingPath());
            c.put("blockType", r.getBlockType());
            c.put("snippet", snippet);
            c.put("score", r.getRerankScore() != null ? r.getRerankScore() : r.getScore());
            c.put("hitTerms", r.getHitTerms());
            citations.add(c);
            if (citations.size() >= 5) {
                break;
            }
        }
        return citations;
    }

    /**
     * 构建 QA 上下文（含引用标注 [来源#n: 文件名(第x页/表名)]）
     */
    private String buildContext(List<SearchResult> searchResults) {
        if (searchResults == null || searchResults.isEmpty()) {
            return "";
        }
        final int MAX_SNIPPET_LEN = 300;
        StringBuilder context = new StringBuilder();
        for (int i = 0; i < searchResults.size(); i++) {
            SearchResult result = searchResults.get(i);
            String snippet = result.getTextContent();
            if (snippet != null && snippet.length() > MAX_SNIPPET_LEN) {
                snippet = snippet.substring(0, MAX_SNIPPET_LEN) + "…";
            }
            String fileLabel = result.getFileName() != null ? result.getFileName() : "unknown";
            String pageLabel = result.getPageNo() != null ? "第" + result.getPageNo() + "页" : "";
            String tableLabel = "table".equalsIgnoreCase(result.getBlockType()) ? "表" : "";
            context.append(String.format("[来源#%d: %s(%s%s)] %s\n",
                    i + 1, fileLabel, pageLabel, tableLabel, snippet));
        }
        return context.toString();
    }

    // ------------------------------------------------------------------
    // 指代检测与历史
    // ------------------------------------------------------------------

    /** 指代词（触发重写） */
    private static final List<String> PRONOUNS = List.of("它", "该指标", "上述", "同上", "那", "这", "其");

    private boolean hasPronoun(String question) {
        if (question == null) {
            return false;
        }
        for (String p : PRONOUNS) {
            if (question.contains(p)) {
                return true;
            }
        }
        return false;
    }

    /**
     * 从历史中找最近的 calc 条目 program
     */
    private List<Map<String, Object>> findLastCalcProgram(List<Map<String, Object>> history) {
        if (history == null) {
            return null;
        }
        for (int i = history.size() - 1; i >= 0; i--) {
            Map<String, Object> item = history.get(i);
            if ("calc".equals(item.get("type")) && item.get("program") instanceof List<?> program) {
                return objectMapper.convertValue(program, new TypeReference<List<Map<String, Object>>>() {
                });
            }
        }
        return null;
    }

    private String getOrCreateConversationId(String userId) {
        String key = "user:" + userId + ":current_conversation";
        String conversationId = redisTemplate.opsForValue().get(key);
        if (conversationId == null) {
            conversationId = UUID.randomUUID().toString();
            redisTemplate.opsForValue().set(key, conversationId, Duration.ofDays(7));
            // 维护会话索引（user:{userId}:conversations，新会话追加到尾部，前端按时间序展示）
            redisTemplate.opsForList().rightPush("user:" + userId + ":conversations", conversationId);
        }
        return conversationId;
    }

    /**
     * 读取对话历史（Map&lt;String,Object&gt; 格式，兼容旧 String 条目）
     */
    private List<Map<String, Object>> getConversationHistory(String conversationId) {
        String key = "conversation:" + conversationId;
        String json = redisTemplate.opsForValue().get(key);
        try {
            if (json == null) {
                return new ArrayList<>();
            }
            return objectMapper.readValue(json, new TypeReference<List<Map<String, Object>>>() {
            });
        } catch (JsonProcessingException e) {
            logger.error("解析对话历史出错: {}", e.getMessage(), e);
            return new ArrayList<>();
        }
    }

    /**
     * 更新对话历史：QA 条目（role/content）或 calc 条目（result/unit/steps/program）
     */
    private void updateConversationHistory(String conversationId, String userMessage,
                                           Object answer, List<Map<String, Object>> program,
                                           List<Map<String, Object>> citations) {
        String key = "conversation:" + conversationId;
        List<Map<String, Object>> history = getConversationHistory(conversationId);
        String timestamp = java.time.LocalDateTime.now()
                .format(java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss"));

        Map<String, Object> userMsg = new HashMap<>();
        userMsg.put("role", "user");
        userMsg.put("content", userMessage);
        userMsg.put("timestamp", timestamp);
        history.add(userMsg);

        if (answer instanceof CalcResult cr && !cr.isCalculable()) {
            // 不可计算的 calc：按 QA 文本存（message）
            Map<String, Object> asst = new HashMap<>();
            asst.put("role", "assistant");
            asst.put("content", cr.message());
            asst.put("timestamp", timestamp);
            history.add(asst);
        } else if (answer instanceof CalcResult cr) {
            // calc 条目（含 program 供指代重写）
            Map<String, Object> calcMsg = new HashMap<>();
            calcMsg.put("type", "calc");
            calcMsg.put("role", "assistant");
            calcMsg.put("content", "计算结果: " + cr.value() + (cr.unit() == null ? "" : cr.unit()));
            calcMsg.put("result", cr.value());
            calcMsg.put("unit", cr.unit());
            calcMsg.put("steps", cr.processSteps());
            calcMsg.put("program", program);
            calcMsg.put("timestamp", timestamp);
            history.add(calcMsg);
        } else {
            // QA 条目
            Map<String, Object> asst = new HashMap<>();
            asst.put("role", "assistant");
            asst.put("content", answer == null ? "" : answer.toString());
            asst.put("timestamp", timestamp);
            if (citations != null && !citations.isEmpty()) {
                // 引用必须和回答一起持久化，否则切换会话/刷新后会丢失 snippet。
                asst.put("citations", citations);
            }
            history.add(asst);
        }

        // 限制历史长度（最近 20 条）
        if (history.size() > 20) {
            history = new ArrayList<>(history.subList(history.size() - 20, history.size()));
        }
        try {
            String json = objectMapper.writeValueAsString(history);
            redisTemplate.opsForValue().set(key, json, Duration.ofDays(7));
        } catch (JsonProcessingException e) {
            logger.error("序列化对话历史出错: {}", e.getMessage(), e);
        }
    }

    /**
     * 转换为 LLM 使用的 role/content 历史（兼容旧 String 条目）
     */
    private List<Map<String, String>> toLlmHistory(List<Map<String, Object>> history) {
        List<Map<String, String>> llm = new ArrayList<>();
        for (Map<String, Object> item : history) {
            Object role = item.get("role");
            Object content = item.get("content");
            if (role != null && content != null) {
                llm.add(Map.of("role", role.toString(), "content", content.toString()));
            }
        }
        return llm;
    }

    // ------------------------------------------------------------------
    // WS 事件发送
    // ------------------------------------------------------------------

    private void sendEvent(WebSocketSession session, Map<String, ?> payload) {
        try {
            session.sendMessage(new TextMessage(objectMapper.writeValueAsString(payload)));
        } catch (Exception e) {
            logger.error("发送事件失败: {}", e.getMessage(), e);
        }
    }

    private void sendResponseChunk(WebSocketSession session, String chunk) {
        if (Boolean.TRUE.equals(stopFlags.get(session.getId()))) {
            return;
        }
        sendEvent(session, Map.of("type", "chunk", "content", chunk, "chunk", chunk));
    }

    private void sendCompletionNotification(WebSocketSession session) {
        sendEvent(session, Map.of(
                "type", "completion",
                "status", "finished",
                "message", "响应已完成",
                "timestamp", System.currentTimeMillis()));
    }

    private void handleError(WebSocketSession session, Throwable error) {
        // error.getMessage() 可能为 null（如 NPE），Map.of 不允许 null 值，需兜底
        String errorMsg = error.getMessage() == null
                ? error.getClass().getSimpleName()
                : error.getMessage();
        logger.error("AI服务错误: {}", errorMsg, error);
        sendEvent(session, Map.of(
                "type", "error",
                "message", "AI服务暂时不可用，请稍后重试",
                "error", errorMsg));
    }

    /**
     * 停止响应
     */
    public void stopResponse(String userId, WebSocketSession session) {
        String sessionId = session.getId();
        stopFlags.put(sessionId, true);
        sendEvent(session, Map.of("type", "stop", "message", "响应已停止", "timestamp", System.currentTimeMillis()));
        new Thread(() -> {
            try {
                Thread.sleep(2000);
                stopFlags.remove(sessionId);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }).start();
    }
}
