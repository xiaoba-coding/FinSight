package com.yizhaoqi.smartpai.model;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.Data;

/**
 * 解析结果块（线格式字段名锁定为 blockType，见 docs/00-索引.md 裁决表）
 *
 * 块类型 blockType：paragraph（正文/OCR文本）、table（表格）、header/footer（页眉页脚）。
 */
@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class ParseBlock {

    /** 块唯一标识（b-001 递增） */
    private String blockId;

    /** 块类型：paragraph/table/header/footer */
    @JsonProperty("blockType")
    private String blockType;

    /** 物理页号（1基） */
    private Integer pageNo;

    /** 正文文本（表格块为空） */
    private String text;

    /** 表格 Markdown 原文（blockType=table 时非空） */
    private String tableMarkdown;

    /** 标题层级路径（"/"分隔全路径；非标题块为空字符串） */
    private String headingPath;

    /** 块外接矩形（pt，左上原点） */
    private BBox bbox;
}
