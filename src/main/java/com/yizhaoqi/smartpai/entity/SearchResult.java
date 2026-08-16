package com.yizhaoqi.smartpai.entity;

import lombok.Data;

import java.util.List;

/**
 * 搜索结果实体（FinSight 扩展）
 *
 * 新增字段：blockType/headingPath/pageNo/tableMarkdown/parentChunkId（检索元数据）、
 * knnScore/bm25Score/rerankScore（双路分数与精排分）、hitTerms（高亮词，前端 &lt;mark&gt;）。
 */
@Data
public class SearchResult {
    private String fileMd5;       // 文件指纹
    private Integer chunkId;      // 文本分块序号
    private String textContent;   // 文本内容（table块为表格Markdown）
    private Double score;         // 最终得分（规则粗排后/精排分）
    private String fileName;      // 原始文件名
    private String userId;        // 上传用户ID
    private String orgTag;        // 组织标签
    private Boolean isPublic;     // 是否公开

    // ---- FinSight 分块元数据（模块03/04） ----
    /** 块类型：paragraph/table */
    private String blockType;

    /** 标题层级路径（/ 分隔全路径） */
    private String headingPath;

    /** 物理页号（1基，引用溯源用） */
    private Integer pageNo;

    /** 表格Markdown原文（blockType=table 时非空） */
    private String tableMarkdown;

    /** 父块chunkId */
    private Integer parentChunkId;

    // ---- 双路检索与精排分数（模块04） ----
    /** KNN 向量路分数（0-1） */
    private Double knnScore;

    /** BM25 关键词路分数（归一化到 0-1） */
    private Double bm25Score;

    /** Qwen3-Reranker 精排分数（0-1，未精排为 null） */
    private Double rerankScore;

    /** query 命中的指标/年份词（前端 &lt;mark&gt; 高亮） */
    private List<String> hitTerms;

    public SearchResult(String fileMd5, Integer chunkId, String textContent, Double score) {
        this(fileMd5, chunkId, textContent, score, null, null, false, null);
    }

    public SearchResult(String fileMd5, Integer chunkId, String textContent, Double score, String fileName) {
        this(fileMd5, chunkId, textContent, score, null, null, false, fileName);
    }

    public SearchResult(String fileMd5, Integer chunkId, String textContent, Double score, String userId, String orgTag, boolean isPublic) {
        this(fileMd5, chunkId, textContent, score, userId, orgTag, isPublic, null);
    }

    public SearchResult(String fileMd5, Integer chunkId, String textContent, Double score, String userId, String orgTag, boolean isPublic, String fileName) {
        this.fileMd5 = fileMd5;
        this.chunkId = chunkId;
        this.textContent = textContent;
        this.score = score;
        this.userId = userId;
        this.orgTag = orgTag;
        this.isPublic = isPublic;
        this.fileName = fileName;
    }
}
