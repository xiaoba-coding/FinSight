package com.yizhaoqi.smartpai.controller;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.core.type.TypeReference;
import com.yizhaoqi.smartpai.exception.CustomException;
import com.yizhaoqi.smartpai.model.User;
import com.yizhaoqi.smartpai.repository.UserRepository;
import com.yizhaoqi.smartpai.utils.JwtUtils;
import com.yizhaoqi.smartpai.utils.LogUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/users/conversation")
public class ConversationController {

    /** 会话索引 TTL（与消息键一致） */
    private static final java.time.Duration CONV_TTL = java.time.Duration.ofDays(7);
    /** 会话标题截取长度 */
    private static final int TITLE_MAX_LEN = 30;

    @Autowired
    private RedisTemplate<String, String> redisTemplate;
    
    @Autowired
    private UserRepository userRepository;

    @Autowired
    private JwtUtils jwtUtils;
    
    @Autowired
    private ObjectMapper objectMapper;

    /**
     * 查询对话历史，从Redis中获取
     */
    @GetMapping
    public ResponseEntity<?> getConversations(
            @RequestHeader("Authorization") String token,
            @RequestParam(required = false) String start_date,
            @RequestParam(required = false) String end_date) {
        
        LogUtils.PerformanceMonitor monitor = LogUtils.startPerformanceMonitor("GET_CONVERSATIONS");
        String username = null;
        try {
            // 从token中提取用户名
            username = jwtUtils.extractUsernameFromToken(token.replace("Bearer ", ""));
            if (username == null || username.isEmpty()) {
                LogUtils.logUserOperation("anonymous", "GET_CONVERSATIONS", "token_validation", "FAILED_INVALID_TOKEN");
                monitor.end("获取对话历史失败：无效token");
                throw new CustomException("无效的token", HttpStatus.UNAUTHORIZED);
            }
            
            LogUtils.logBusiness("GET_CONVERSATIONS", username, "开始查询用户对话历史");
            
            // 获取用户信息
            User user = userRepository.findByUsername(username)
                    .orElseThrow(() -> new CustomException("用户不存在", HttpStatus.NOT_FOUND));
            
            // 尝试不同格式的用户ID来查询Redis
            List<String> possibleUserIds = new ArrayList<>();
            possibleUserIds.add(user.getId().toString());    // 数据库ID（Long转String）
            possibleUserIds.add(username);                 // 用户名
            possibleUserIds.add(String.valueOf(user.getId())); // 另一种数据库ID格式
            
            // 检查所有Redis键，尝试找到与用户相关的会话ID
            List<String> matchingKeys = new ArrayList<>();
            for (String uId : possibleUserIds) {
                String key = "user:" + uId + ":current_conversation";
                String conversationId = redisTemplate.opsForValue().get(key);
                if (conversationId != null) {
                    matchingKeys.add(key);
                    LogUtils.logBusiness("GET_CONVERSATIONS", username, "找到对话会话ID: %s", conversationId);
                    return getConversationsFromRedis(conversationId, username, start_date, end_date, monitor);
                }
                
                LogUtils.logBusiness("GET_CONVERSATIONS", username, "尝试查找Redis键: %s, 结果: 未找到", key);
            }
            
            // 无法找到任何对话记录
            LogUtils.logBusiness("GET_CONVERSATIONS", username, "没有找到对话历史，尝试过的用户ID: %s", possibleUserIds);
            LogUtils.logUserOperation(username, "GET_CONVERSATIONS", "conversation_history", "SUCCESS_EMPTY");
            monitor.end("获取对话历史成功（空结果）");
            
            // 构建统一响应格式
            Map<String, Object> response = new HashMap<>();
            response.put("code", 200);
            response.put("message", "获取对话历史成功");
            response.put("data", new ArrayList<>());
            return ResponseEntity.ok().body(response);
            
        } catch (CustomException e) {
            LogUtils.logBusinessError("GET_CONVERSATIONS", username, "获取对话历史失败: %s", e, e.getMessage());
            monitor.end("获取对话历史失败: " + e.getMessage());
            return ResponseEntity.status(e.getStatus()).body(Map.of("code", e.getStatus().value(), "message", e.getMessage()));
        } catch (Exception e) {
            LogUtils.logBusinessError("GET_CONVERSATIONS", username, "获取对话历史异常: %s", e, e.getMessage());
            monitor.end("获取对话历史异常: " + e.getMessage());
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).body(Map.of("code", 500, "message", "服务器内部错误: " + e.getMessage()));
        }
    }
    
    /**
     * 从Redis获取对话历史
     */
    private ResponseEntity<?> getConversationsFromRedis(String conversationId, String username, String start_date, String end_date, LogUtils.PerformanceMonitor monitor) {
        // 从Redis获取对话历史
        String key = "conversation:" + conversationId;
        String json = redisTemplate.opsForValue().get(key);
        
        List<Map<String, Object>> formattedConversations = new ArrayList<>();
        if (json != null) {
            try {
                // 将原始Redis数据转换为前端可用的格式
                List<Map<String, Object>> history = objectMapper.readValue(json,
                        new TypeReference<List<Map<String, Object>>>() {});
                
                // 解析时间范围
                LocalDateTime startDateTime = null;
                LocalDateTime endDateTime = null;
                
                if (start_date != null && !start_date.trim().isEmpty()) {
                    try {
                        startDateTime = parseDateTime(start_date);
                        LogUtils.logBusiness("GET_CONVERSATIONS", username, "解析起始时间: %s -> %s", start_date, startDateTime);
                    } catch (Exception e) {
                        LogUtils.logBusinessError("GET_CONVERSATIONS", username, "起始时间解析失败: %s", e, start_date);
                        throw new CustomException("起始时间格式错误: " + start_date, HttpStatus.BAD_REQUEST);
                    }
                }
                
                if (end_date != null && !end_date.trim().isEmpty()) {
                    try {
                        endDateTime = parseDateTime(end_date);
                        LogUtils.logBusiness("GET_CONVERSATIONS", username, "解析结束时间: %s -> %s", end_date, endDateTime);
                    } catch (Exception e) {
                        LogUtils.logBusinessError("GET_CONVERSATIONS", username, "结束时间解析失败: %s", e, end_date);
                        throw new CustomException("结束时间格式错误: " + end_date, HttpStatus.BAD_REQUEST);
                    }
                }
                
                // 将对话转换为前端需要的格式，使用存储的时间戳并进行时间过滤
                for (Map<String, Object> message : history) {
                    String messageTimestamp = String.valueOf(message.getOrDefault("timestamp", "未知时间"));
                    
                    // 时间过滤
                    if (startDateTime != null || endDateTime != null) {
                        if (!"未知时间".equals(messageTimestamp)) {
                            try {
                                LocalDateTime messageDateTime = LocalDateTime.parse(messageTimestamp, 
                                    DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss"));
                                
                                // 检查是否在时间范围内
                                if (startDateTime != null && messageDateTime.isBefore(startDateTime)) {
                                    continue; // 跳过早于起始时间的消息
                                }
                                if (endDateTime != null && messageDateTime.isAfter(endDateTime)) {
                                    continue; // 跳过晚于结束时间的消息
                                }
                            } catch (Exception e) {
                                // 时间戳格式不正确，跳过过滤（包含所有消息）
                                LogUtils.logBusinessError("GET_CONVERSATIONS", username, "消息时间戳格式错误: %s", e, messageTimestamp);
                            }
                        }
                        // 如果是"未知时间"且设置了时间过滤，跳过该消息
                        else if (startDateTime != null || endDateTime != null) {
                            continue;
                        }
                    }
                    
                    // 保留 citations/calcSteps 等结构化字段，不再把历史消息裁剪成 role/content。
                    Map<String, Object> messageWithTimestamp = new HashMap<>(message);
                    messageWithTimestamp.put("timestamp", messageTimestamp);
                    formattedConversations.add(messageWithTimestamp);
                }
                
                LogUtils.logBusiness("GET_CONVERSATIONS", username, "从Redis中获取到 %d 条对话记录，过滤后剩余 %d 条，会话ID: %s", 
                        history.size(), formattedConversations.size(), conversationId);
                LogUtils.logUserOperation(username, "GET_CONVERSATIONS", "conversation_history", "SUCCESS");
                monitor.end("获取对话历史成功");
            } catch (JsonProcessingException e) {
                LogUtils.logBusinessError("GET_CONVERSATIONS", username, "解析对话历史出错", e);
                monitor.end("解析对话历史失败");
                throw new CustomException("解析对话历史失败", HttpStatus.INTERNAL_SERVER_ERROR);
            }
        } else {
            LogUtils.logBusiness("GET_CONVERSATIONS", username, "会话ID %s 在Redis中找不到对应的历史记录", conversationId);
            LogUtils.logUserOperation(username, "GET_CONVERSATIONS", "conversation_history", "SUCCESS_EMPTY");
            monitor.end("获取对话历史成功（空结果）");
        }
        
        // 构建统一响应格式
        Map<String, Object> response = new HashMap<>();
        response.put("code", 200);
        response.put("message", "获取对话历史成功");
        response.put("data", formattedConversations);
        return ResponseEntity.ok().body(response);
    }
    
    /**
     * 会话列表：返回用户全部会话（含标题/最近时间）与当前会话 ID
     *
     * 会话索引：Redis List `user:{username}:conversations`（创建时由 ChatHandler 维护）。
     */
    @GetMapping("/list")
    public ResponseEntity<?> listConversations(@RequestHeader("Authorization") String token) {
        LogUtils.PerformanceMonitor monitor = LogUtils.startPerformanceMonitor("LIST_CONVERSATIONS");
        String username = null;
        try {
            username = jwtUtils.extractUsernameFromToken(token.replace("Bearer ", ""));
            if (username == null || username.isEmpty()) {
                throw new CustomException("无效的token", HttpStatus.UNAUTHORIZED);
            }

            List<String> ids = redisTemplate.opsForList().range("user:" + username + ":conversations", 0, -1);
            List<Map<String, Object>> conversations = new ArrayList<>();
            if (ids != null) {
                for (String id : ids) {
                    Map<String, Object> item = new HashMap<>();
                    item.put("conversationId", id);
                    item.put("title", extractConversationTitle(id));
                    item.put("createdAt", extractConversationTime(id));
                    conversations.add(item);
                }
            }
            String current = redisTemplate.opsForValue().get("user:" + username + ":current_conversation");

            Map<String, Object> data = new HashMap<>();
            data.put("list", conversations);
            data.put("current", current);

            LogUtils.logUserOperation(username, "LIST_CONVERSATIONS", "conversation_list", "SUCCESS");
            monitor.end("获取会话列表成功");
            return ResponseEntity.ok(Map.of("code", 200, "message", "获取会话列表成功", "data", data));
        } catch (CustomException e) {
            monitor.end("获取会话列表失败: " + e.getMessage());
            return ResponseEntity.status(e.getStatus()).body(Map.of("code", e.getStatus().value(), "message", e.getMessage()));
        } catch (Exception e) {
            LogUtils.logBusinessError("LIST_CONVERSATIONS", username, "获取会话列表异常", e);
            monitor.end("获取会话列表异常: " + e.getMessage());
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).body(Map.of("code", 500, "message", "获取会话列表失败"));
        }
    }

    /**
     * 新建会话：生成 conversationId 并设为当前会话
     */
    @PostMapping
    public ResponseEntity<?> createConversation(@RequestHeader("Authorization") String token) {
        LogUtils.PerformanceMonitor monitor = LogUtils.startPerformanceMonitor("CREATE_CONVERSATION");
        String username = null;
        try {
            username = jwtUtils.extractUsernameFromToken(token.replace("Bearer ", ""));
            if (username == null || username.isEmpty()) {
                throw new CustomException("无效的token", HttpStatus.UNAUTHORIZED);
            }

            String conversationId = UUID.randomUUID().toString();
            String userKey = "user:" + username;
            // 设为当前会话并初始化空历史
            redisTemplate.opsForValue().set(userKey + ":current_conversation", conversationId, CONV_TTL);
            redisTemplate.opsForValue().set("conversation:" + conversationId, "[]", CONV_TTL);
            redisTemplate.opsForList().rightPush(userKey + ":conversations", conversationId);

            LogUtils.logUserOperation(username, "CREATE_CONVERSATION", conversationId, "SUCCESS");
            monitor.end("新建会话成功");
            return ResponseEntity.ok(Map.of("code", 200, "message", "新建会话成功",
                    "data", Map.of("conversationId", conversationId)));
        } catch (CustomException e) {
            monitor.end("新建会话失败: " + e.getMessage());
            return ResponseEntity.status(e.getStatus()).body(Map.of("code", e.getStatus().value(), "message", e.getMessage()));
        } catch (Exception e) {
            LogUtils.logBusinessError("CREATE_CONVERSATION", username, "新建会话异常", e);
            monitor.end("新建会话异常: " + e.getMessage());
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).body(Map.of("code", 500, "message", "新建会话失败"));
        }
    }

    /**
     * 切换当前会话（会话不存在返回 404）
     */
    @PutMapping("/current/{conversationId}")
    public ResponseEntity<?> switchConversation(@PathVariable String conversationId,
                                                @RequestHeader("Authorization") String token) {
        LogUtils.PerformanceMonitor monitor = LogUtils.startPerformanceMonitor("SWITCH_CONVERSATION");
        String username = null;
        try {
            username = jwtUtils.extractUsernameFromToken(token.replace("Bearer ", ""));
            if (username == null || username.isEmpty()) {
                throw new CustomException("无效的token", HttpStatus.UNAUTHORIZED);
            }
            if (!Boolean.TRUE.equals(redisTemplate.hasKey("conversation:" + conversationId))) {
                return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("code", 404, "message", "会话不存在"));
            }

            redisTemplate.opsForValue().set("user:" + username + ":current_conversation", conversationId, CONV_TTL);

            LogUtils.logUserOperation(username, "SWITCH_CONVERSATION", conversationId, "SUCCESS");
            monitor.end("切换会话成功");
            return ResponseEntity.ok(Map.of("code", 200, "message", "切换会话成功"));
        } catch (CustomException e) {
            monitor.end("切换会话失败: " + e.getMessage());
            return ResponseEntity.status(e.getStatus()).body(Map.of("code", e.getStatus().value(), "message", e.getMessage()));
        } catch (Exception e) {
            LogUtils.logBusinessError("SWITCH_CONVERSATION", username, "切换会话异常", e);
            monitor.end("切换会话异常: " + e.getMessage());
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).body(Map.of("code", 500, "message", "切换会话失败"));
        }
    }

    /**
     * 删除会话（消息 + 索引移除；若为当前会话则重置，下次自动新建）
     */
    @DeleteMapping("/{conversationId}")
    public ResponseEntity<?> deleteConversation(@PathVariable String conversationId,
                                                @RequestHeader("Authorization") String token) {
        LogUtils.PerformanceMonitor monitor = LogUtils.startPerformanceMonitor("DELETE_CONVERSATION");
        String username = null;
        try {
            username = jwtUtils.extractUsernameFromToken(token.replace("Bearer ", ""));
            if (username == null || username.isEmpty()) {
                throw new CustomException("无效的token", HttpStatus.UNAUTHORIZED);
            }

            String userKey = "user:" + username;
            // 删除消息与索引项
            redisTemplate.delete("conversation:" + conversationId);
            redisTemplate.opsForList().remove(userKey + ":conversations", 0, conversationId);
            // 若删除的是当前会话，清空 current（下次消息自动新建会话）
            String current = redisTemplate.opsForValue().get(userKey + ":current_conversation");
            if (conversationId.equals(current)) {
                redisTemplate.delete(userKey + ":current_conversation");
            }

            LogUtils.logUserOperation(username, "DELETE_CONVERSATION", conversationId, "SUCCESS");
            monitor.end("删除会话成功");
            return ResponseEntity.ok(Map.of("code", 200, "message", "删除会话成功"));
        } catch (CustomException e) {
            monitor.end("删除会话失败: " + e.getMessage());
            return ResponseEntity.status(e.getStatus()).body(Map.of("code", e.getStatus().value(), "message", e.getMessage()));
        } catch (Exception e) {
            LogUtils.logBusinessError("DELETE_CONVERSATION", username, "删除会话异常", e);
            monitor.end("删除会话异常: " + e.getMessage());
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).body(Map.of("code", 500, "message", "删除会话失败"));
        }
    }

    /**
     * 从会话历史提取标题（第一条 user 消息前 30 字；空会话显示占位）
     */
    private String extractConversationTitle(String conversationId) {
        String json = redisTemplate.opsForValue().get("conversation:" + conversationId);
        if (json == null || json.isBlank() || "[]".equals(json)) {
            return "新会话";
        }
        try {
            List<Map<String, Object>> history = objectMapper.readValue(json,
                    new TypeReference<List<Map<String, Object>>>() {});
            for (Map<String, Object> msg : history) {
                if ("user".equals(msg.get("role"))) {
                    String content = String.valueOf(msg.getOrDefault("content", ""));
                    return content.length() > TITLE_MAX_LEN ? content.substring(0, TITLE_MAX_LEN) : content;
                }
            }
        } catch (Exception e) {
            LogUtils.logBusinessError("EXTRACT_CONVERSATION_TITLE", "system", "提取会话标题失败: %s", e, conversationId);
        }
        return "新会话";
    }

    /**
     * 从会话历史提取创建时间（第一条消息时间戳）
     */
    private String extractConversationTime(String conversationId) {
        String json = redisTemplate.opsForValue().get("conversation:" + conversationId);
        if (json == null || json.isBlank() || "[]".equals(json)) {
            return null;
        }
        try {
            List<Map<String, Object>> history = objectMapper.readValue(json,
                    new TypeReference<List<Map<String, Object>>>() {});
            if (!history.isEmpty()) {
                return String.valueOf(history.get(0).getOrDefault("timestamp", ""));
            }
        } catch (Exception e) {
            LogUtils.logBusinessError("EXTRACT_CONVERSATION_TIME", "system", "提取会话时间失败: %s", e, conversationId);
        }
        return null;
    }

    /**
     * 解析日期时间字符串，支持多种格式
     */
    private LocalDateTime parseDateTime(String dateTimeStr) {
        if (dateTimeStr == null || dateTimeStr.trim().isEmpty()) {
            return null;
        }
        
        try {
            // 尝试标准格式解析 (2023-01-01T12:00:00)
            return LocalDateTime.parse(dateTimeStr);
        } catch (DateTimeParseException e1) {
            try {
                // 尝试解析不带秒的格式 (2023-01-01T12:00)
                if (dateTimeStr.length() == 16) {
                    return LocalDateTime.parse(dateTimeStr + ":00");
                }
                
                // 尝试解析不带分钟和秒的格式 (2023-01-01T12)
                if (dateTimeStr.length() == 13) {
                    return LocalDateTime.parse(dateTimeStr + ":00:00");
                }
                
                // 尝试解析日期格式 (2023-01-01)
                if (dateTimeStr.length() == 10) {
                    return LocalDateTime.parse(dateTimeStr + "T00:00:00");
                }
                
                // 如果以上都失败，尝试使用自定义格式解析
                DateTimeFormatter formatter = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm");
                return LocalDateTime.parse(dateTimeStr, formatter);
            } catch (Exception e2) {
                LogUtils.logBusinessError("PARSE_DATETIME", "system", "无法解析日期时间: %s", e2, dateTimeStr);
                throw new CustomException("无效的日期格式: " + dateTimeStr, HttpStatus.BAD_REQUEST);
            }
        }
    }


}
