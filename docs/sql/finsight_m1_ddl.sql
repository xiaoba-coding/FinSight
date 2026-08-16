-- ============================================================
-- FinSight RAG M1 增量 DDL（在 PaiSmart 库上执行）
-- 说明：JPA ddl-auto=update 可自动加列，但唯一索引不可靠，需显式执行本脚本
-- 库名迁移（M2）：CREATE DATABASE finsight_rag ... 后由 JPA 重建表
-- ============================================================

-- 1. document_vectors 新增 FinSight 分块元数据字段
ALTER TABLE document_vectors
    ADD COLUMN block_type      VARCHAR(20)  DEFAULT NULL COMMENT '块类型：paragraph/table/header/footer',
    ADD COLUMN heading_path    VARCHAR(512) DEFAULT NULL COMMENT '标题层级路径（/分隔全路径，无标题为空）',
    ADD COLUMN page_no         INT          DEFAULT NULL COMMENT '物理页号（1基）',
    ADD COLUMN table_markdown  LONGTEXT     DEFAULT NULL COMMENT '表格Markdown原文（blockType=table时非空）',
    ADD COLUMN parent_chunk_id INT          DEFAULT NULL COMMENT '父块chunkId（标题块回填，无父为NULL）',
    ADD COLUMN scanned         TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否为扫描件占位块',
    ADD COLUMN ocr_confidence  DECIMAL(8,4) DEFAULT NULL COMMENT 'OCR平均置信度',
    ADD COLUMN bbox_x0         DECIMAL(8,2) DEFAULT NULL COMMENT '块外接矩形左上X（pt，左上原点）',
    ADD COLUMN bbox_y0         DECIMAL(8,2) DEFAULT NULL COMMENT '块外接矩形左上Y',
    ADD COLUMN bbox_x1         DECIMAL(8,2) DEFAULT NULL COMMENT '块外接矩形右下X',
    ADD COLUMN bbox_y1         DECIMAL(8,2) DEFAULT NULL COMMENT '块外接矩形右下Y';

-- 2. (file_md5, chunk_id) 联合唯一索引（幂等先删后插 + 唯一兜底）
-- 若已有重复数据请先清理：DELETE FROM document_vectors GROUP BY file_md5, chunk_id HAVING COUNT(*)>1 的重复行
ALTER TABLE document_vectors
    ADD UNIQUE INDEX uk_filemd5_chunkid (file_md5, chunk_id);

-- 3. 检索辅助索引
ALTER TABLE document_vectors
    ADD INDEX idx_heading_path (heading_path(255)),
    ADD INDEX idx_block_type (block_type);

-- ============================================================
-- 库名迁移（M2 执行）：
--   CREATE DATABASE finsight_rag DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
--   修改 application*.yml 数据源 url 中 PaiSmart → finsight_rag；
--   JPA ddl-auto=update 自动建表后，再执行本文件的字段/索引语句。
-- ============================================================
