package com.yizhaoqi.smartpai.model;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import lombok.Data;

import java.util.List;

/**
 * Python 解析服务响应模型（对应 /parse 输出契约 v1.0）
 *
 * 契约唯一源：python/parse-service/schemas/parse_result.schema.json
 * 本类纳入契约测试：ParseResult 反序列化测试防字段漂移。
 */
@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class ParseResult {

    /** 文档指纹（应等于请求 fileMd5，契约校验项） */
    private String docId;

    /** 源文件名 */
    private String sourceFile;

    /** PDF 总页数 */
    private Integer totalPages;

    /** 契约版本，固定 "1.0"（契约校验项） */
    private String version;

    /** 是否为扫描件（含 OCR 块） */
    private Boolean scanned;

    /** OCR 平均置信度（0-1，非扫描件为 null） */
    private Double ocrConfidence;

    /** OCR 错误信息（如 OCR_MODEL_MISSING，null 表示正常） */
    private String ocrError;

    /** 结构化块列表（按 pageNo + 阅读顺序排序） */
    private List<ParseBlock> blocks;
}
