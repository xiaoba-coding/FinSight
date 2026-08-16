package com.yizhaoqi.smartpai.controller;

import com.yizhaoqi.smartpai.service.ParseService;
import com.yizhaoqi.smartpai.service.VectorizationService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.io.File;
import java.io.IOException;
import java.util.Map;

/**
 * 评测/批量入库接口（M1 T1.13，主控裁决 #7）
 *
 * POST /api/v1/eval/ingest：将 PDF 走生产链路（ParseService 主链路 → HierarchicalChunker → 向量化 → ES）
 * 入库，数据隔离于 test-eval 命名空间（userId=test-eval、orgTag=eval），供 M4 评测与批量语料入库使用。
 *
 * 安全：仅接受 allowed-base-dir 白名单内的本地文件路径（canonical path 前缀校验，防路径穿越）。
 */
@RestController
@RequestMapping("/api/v1/eval")
public class EvalController {

    private static final Logger logger = LoggerFactory.getLogger(EvalController.class);

    /** 评测命名空间用户 ID（不要求存在于 users 表，仅用于权限过滤隔离） */
    private static final String EVAL_USER = "test-eval";
    /** 评测命名空间组织标签 */
    private static final String EVAL_ORG = "eval";

    @Autowired
    private ParseService parseService;

    @Autowired
    private VectorizationService vectorizationService;

    @Autowired
    private com.yizhaoqi.smartpai.repository.DocumentVectorRepository documentVectorRepository;

    @Value("${finsight.python-parse.allowed-base-dir}")
    private String allowedBaseDir;

    /** 入库请求体 */
    public record IngestRequest(String fileMd5, String filePath, String indexName) {
        public IngestRequest {
            indexName = (indexName == null || indexName.isBlank()) ? null : indexName;
        }
    }

    /**
     * 评测/批量入库：解析 → 层级分块 → 向量化 → ES
     *
     * @param req fileMd5 文件 MD5；filePath 白名单内本地绝对路径；indexName 可选（A/B 评测指定目标索引，默认 knowledge_base）
     * @return {fileMd5, chunkCount, scannedOnly, message}
     */
    @PostMapping("/ingest")
    public ResponseEntity<Map<String, Object>> ingest(@RequestBody IngestRequest req) {
        if (req.fileMd5() == null || req.filePath() == null) {
            return ResponseEntity.badRequest().body(Map.of("code", 400, "message", "fileMd5 与 filePath 必填"));
        }
        try {
            // 白名单校验：防路径穿越
            if (!isWithinAllowedDir(req.filePath())) {
                return ResponseEntity.badRequest().body(
                        Map.of("code", 400, "message", "filePath 不在 allowed-base-dir 白名单内"));
            }

            // 1. 主链路解析 + 层级分块 + 落库（Python 失败自动降级 Tika）
            ParseService.ParseOutcome outcome = parseService.parseAndSave(
                    req.fileMd5(), req.filePath(), EVAL_USER, EVAL_ORG, false);
            logger.info("评测入库解析完成，fileMd5: {}, outcome: {}", req.fileMd5(), outcome);

            // 2. 扫描件占位跳过向量化
            if (outcome.scannedOnly()) {
                return ResponseEntity.ok(Map.of(
                        "fileMd5", req.fileMd5(),
                        "chunkCount", 1,
                        "scannedOnly", true,
                        "message", outcome.message()));
            }

            // 3. 向量化并写入 ES（indexName 可指定 A/B 评测索引）
            vectorizationService.vectorize(req.fileMd5(), EVAL_USER, EVAL_ORG, false, req.indexName());

            return ResponseEntity.ok(Map.of(
                    "fileMd5", req.fileMd5(),
                    "chunkCount", outcome.chunkCount(),
                    "scannedOnly", false,
                    "message", outcome.message() == null ? "ok" : outcome.message()));
        } catch (Exception e) {
            logger.error("评测入库失败，fileMd5: {}", req.fileMd5(), e);
            return ResponseEntity.internalServerError().body(
                    Map.of("code", 500, "message", "入库失败: " + e.getMessage()));
        }
    }

    /**
     * 仅向量化：对已解析入库的文件重新 embedding + ES 写入（不重新解析）
     *
     * 用于批量入库时向量化失败后的补偿（如 DNS/API 限流），或 embedding 参数调整后重跑。
     * 校验：fileMd5 必须为 32 位且已存在于 document_vectors（杜绝"假成功"空转）。
     *
     * @param req fileMd5 文件 MD5（须已存在于 document_vectors）；indexName 可选（A/B 评测指定目标索引）
     * @return {fileMd5, chunkCount, skipped, message}
     */
    @PostMapping("/revectorize")
    public ResponseEntity<Map<String, Object>> revectorize(@RequestBody IngestRequest req) {
        if (req.fileMd5() == null || req.fileMd5().length() != 32) {
            return ResponseEntity.badRequest().body(
                    Map.of("code", 400, "message", "fileMd5 必须为 32 位 MD5"));
        }
        try {
            // 校验分块已存在（避免 16 位 md5/未入库文件空转返回 200）
            var existing = documentVectorRepository.findByFileMd5(req.fileMd5());
            if (existing == null || existing.isEmpty()) {
                return ResponseEntity.status(404).body(
                        Map.of("code", 404, "message", "该 fileMd5 未入库，请先 ingest"));
            }
            vectorizationService.vectorize(req.fileMd5(), EVAL_USER, EVAL_ORG, false, req.indexName());
            return ResponseEntity.ok(Map.of(
                    "fileMd5", req.fileMd5(),
                    "chunkCount", existing.size(),
                    "message", "ok"));
        } catch (Exception e) {
            logger.error("重向量化失败，fileMd5: {}", req.fileMd5(), e);
            return ResponseEntity.internalServerError().body(
                    Map.of("code", 500, "message", "重向量化失败: " + e.getMessage()));
        }
    }

    /**
     * 归属迁移（开发/演示用）：将 ES 中 test-eval 数据归属改为指定用户（update_by_query，秒级）
     *
     * 权限过滤修复后，测试用户（finsight_test）无法看到 test-eval 归属的数据；
     * 本接口将数据 userId 批量改为目标用户，供前端演示与检索验证。
     *
     * @param toUserId 目标用户数字ID（如 finsight_test 的 id）
     * @return 迁移文档数
     */
    @PostMapping("/ownership")
    public ResponseEntity<Map<String, Object>> fixOwnership(@RequestParam String toUserId) {
        try {
            co.elastic.clients.elasticsearch.ElasticsearchClient esClient = esClient();
            co.elastic.clients.elasticsearch.core.UpdateByQueryRequest req =
                    co.elastic.clients.elasticsearch.core.UpdateByQueryRequest.of(u -> u
                            .index("knowledge_base")
                            .query(q -> q.term(t -> t.field("userId").value("test-eval")))
                            .conflicts(co.elastic.clients.elasticsearch._types.Conflicts.Proceed)  // 版本冲突继续，避免 409 中止
                            .script(s -> s.inline(i -> i
                                    .lang("painless")
                                    .source("ctx._source.userId = '" + toUserId + "'")))
                            // 23万+ 文档迁移超过默认 30s，放宽请求级超时
                            .timeout(t -> t.time("5m")));
            var resp = esClient.updateByQuery(req);
            long updated = resp.updated();
            return ResponseEntity.ok(Map.of(
                    "updated", updated,
                    "message", "归属迁移完成"));
        } catch (Exception e) {
            logger.error("归属迁移失败", e);
            return ResponseEntity.internalServerError().body(
                    Map.of("code", 500, "message", "归属迁移失败: " + e.getMessage()));
        }
    }

    /**
     * 获取 ES 客户端（懒加载注入）
     */
    @Autowired
    private co.elastic.clients.elasticsearch.ElasticsearchClient esClientBean;

    private co.elastic.clients.elasticsearch.ElasticsearchClient esClient() {
        return esClientBean;
    }

    /**
     * 白名单前缀校验（canonical path，防路径穿越）
     */
    private boolean isWithinAllowedDir(String filePath) throws IOException {
        String canonical = new File(filePath).getCanonicalPath();
        String base = new File(allowedBaseDir).getCanonicalPath();
        return canonical.startsWith(base);
    }
}
