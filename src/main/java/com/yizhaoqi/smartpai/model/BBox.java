package com.yizhaoqi.smartpai.model;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import lombok.Data;

/**
 * 块外接矩形（PDF 坐标系，单位 pt，左上原点）
 *
 * 用于"页码+报表位置"引用溯源：检索命中块后，前端可按 pageNo+bbox 定位原文位置。
 */
@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class BBox {

    /** 左上角 X */
    private Double x0;

    /** 左上角 Y */
    private Double y0;

    /** 右下角 X */
    private Double x1;

    /** 右下角 Y */
    private Double y1;
}
