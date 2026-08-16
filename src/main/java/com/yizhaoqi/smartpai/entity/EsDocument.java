package com.yizhaoqi.smartpai.entity;


import lombok.Data;

/**
 * Elasticsearch存储的文档实体类
 * 包含文档内容、权限信息与 FinSight 分块元数据
 *
 * 新增字段（模块03）：blockType/headingPath/pageNo/tableMarkdown/parentChunkId，
 * 对应 ES mapping v2（_meta.version=2），支撑按类型/标题路径检索与表格溯源。
 */
@Data
public class EsDocument {

    private String id;             // 文档唯一标识（fileMd5:chunkId 确定性覆盖写）
    private String fileMd5;        // 文件指纹
    private Integer chunkId;       // 文本分块序号
    private String textContent;    // 文本内容（table块为表格Markdown）
    private float[] vector;        // 向量数据（2048维）
    private String modelVersion;   // 向量生成模型版本
    private String userId;         // 上传用户ID（数字ID字符串）
    private String orgTag;         // 组织标签
    private boolean isPublic;      // 是否公开

    /** 原始文件名（入库时从 file_upload 回填；供引用溯源直接使用，不再依赖检索时回查） */
    private String fileName;

    /** 块类型：paragraph/table（FinSight 新增） */
    private String blockType;

    /** 标题层级路径（"/"分隔全路径，无标题为""） */
    private String headingPath;

    /** 物理页号（1基） */
    private Integer pageNo;

    /** 表格Markdown原文（blockType=table 时非空） */
    private String tableMarkdown;

    /** 父块chunkId（parent-child 检索） */
    private Integer parentChunkId;

    /**
     * 默认构造函数，用于Jackson反序列化
     */
    public EsDocument() {
    }

    /**
     * 完整构造函数（15参，含 fileName 与分块元数据）
     */
    public EsDocument(String id, String fileMd5, int chunkId, String content,
                      float[] vector, String modelVersion,
                      String userId, String orgTag, boolean isPublic,
                      String fileName,
                      String blockType, String headingPath, Integer pageNo,
                      String tableMarkdown, Integer parentChunkId) {
        this.id = id;
        this.fileMd5 = fileMd5;
        this.chunkId = chunkId;
        this.textContent = content;
        this.vector = vector;
        this.modelVersion = modelVersion;
        this.userId = userId;
        this.orgTag = orgTag;
        this.isPublic = isPublic;
        this.fileName = fileName;
        this.blockType = blockType;
        this.headingPath = headingPath;
        this.pageNo = pageNo;
        this.tableMarkdown = tableMarkdown;
        this.parentChunkId = parentChunkId;
    }

    /**
     * 兼容旧调用方的 9 参构造函数（仅 id/fileMd5/chunkId/content/vector/modelVersion/userId/orgTag/isPublic）
     */
    public EsDocument(String id, String fileMd5, int chunkId, String content,
                      float[] vector, String modelVersion,
                      String userId, String orgTag, boolean isPublic) {
        this(id, fileMd5, chunkId, content, vector, modelVersion, userId, orgTag, isPublic,
                null, null, null, null, null, null);
    }
}
