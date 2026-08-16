package com.yizhaoqi.smartpai.model;

import jakarta.persistence.*;
import lombok.Data;

/**
 * 文档向量实体类
 * 用于存储文本分块和相关元数据
 *
 * FinSight RAG 扩展字段说明：
 * - blockType/headingPath/pageNo/tableMarkdown：支撑层级分块、表格整块入库与检索元数据
 * - parentChunkId：父子分块（标题块为父块），支撑 parent-child 检索
 * - scanned/ocrConfidence：扫描件 OCR 占位标记
 * - bboxX0~bboxY1：块外接矩形（pt，左上原点），支撑"页码+报表位置"引用溯源
 */
@Data
@Entity
@Table(name = "document_vectors",
        uniqueConstraints = @UniqueConstraint(name = "uk_filemd5_chunkid",
                columnNames = {"file_md5", "chunk_id"}))
public class DocumentVector {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long vectorId;

    /** 文件MD5指纹 */
    @Column(nullable = false, length = 32, name = "file_md5")
    private String fileMd5;

    /** 分块序号（同一文件内从1递增） */
    @Column(nullable = false, name = "chunk_id")
    private Integer chunkId;

    /** 分块文本内容（table块为表格Markdown） */
    @Lob
    @Column(name = "text_content", columnDefinition = "LONGTEXT")
    private String textContent;

    /** 向量模型版本 */
    @Column(length = 32, name = "model_version")
    private String modelVersion;

    /** 上传用户ID */
    @Column(nullable = false, name = "user_id", length = 64)
    private String userId;

    /** 文件所属组织标签 */
    @Column(name = "org_tag", length = 50)
    private String orgTag;

    /** 文件是否公开 */
    @Column(name = "is_public", nullable = false)
    private boolean isPublic = false;

    /** 块类型：paragraph/table/header/footer */
    @Column(name = "block_type", length = 20)
    private String blockType;

    /** 标题层级路径（"/"分隔全路径，无标题为""） */
    @Column(name = "heading_path", length = 512)
    private String headingPath;

    /** 物理页号（1基） */
    @Column(name = "page_no")
    private Integer pageNo;

    /** 表格Markdown原文（blockType=table 时非空） */
    @Lob
    @Column(name = "table_markdown", columnDefinition = "LONGTEXT")
    private String tableMarkdown;

    /** 父块chunkId（标题块回填；无父为 null） */
    @Column(name = "parent_chunk_id")
    private Integer parentChunkId;

    /** 是否为扫描件占位块（OCR不可用时） */
    @Column(name = "scanned", nullable = false)
    private boolean scanned = false;

    /** OCR平均置信度 */
    @Column(name = "ocr_confidence", columnDefinition = "DECIMAL(8,4)")
    private Double ocrConfidence;

    /** 块外接矩形左上角X（pt，左上原点） */
    @Column(name = "bbox_x0", columnDefinition = "DECIMAL(8,2)")
    private Double bboxX0;

    /** 块外接矩形左上角Y */
    @Column(name = "bbox_y0", columnDefinition = "DECIMAL(8,2)")
    private Double bboxY0;

    /** 块外接矩形右下角X */
    @Column(name = "bbox_x1", columnDefinition = "DECIMAL(8,2)")
    private Double bboxX1;

    /** 块外接矩形右下角Y */
    @Column(name = "bbox_y1", columnDefinition = "DECIMAL(8,2)")
    private Double bboxY1;
}
