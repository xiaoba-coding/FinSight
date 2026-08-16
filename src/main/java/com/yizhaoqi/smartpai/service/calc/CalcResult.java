package com.yizhaoqi.smartpai.service.calc;

import java.util.List;

/**
 * 计算结果（模块05，主控裁决 steps 四端统一 [{step,value,unit}]）
 *
 * @param value        计算结果数值（不可计算为 null）
 * @param unit         整体单位（元/%/倍）
 * @param processSteps 计算步骤 [{step:"营业总收入 = 4,110.5万元", value:41105000.0, unit:"元"}, ...]
 * @param calculable   是否可精确计算（false 时 message 含失败原因，调用方降级 QA）
 * @param message      失败原因或说明
 */
public record CalcResult(Double value, String unit, List<Step> processSteps,
                         boolean calculable, String message) {

    /** 计算步骤（四端统一结构） */
    public record Step(String step, Double value, String unit) {
    }

    /** 精确计算成功 */
    public static CalcResult success(Double value, String unit, List<Step> steps) {
        return new CalcResult(value, unit, steps, true, null);
    }

    /** 不可精确计算（语义失败/程序生成失败） */
    public static CalcResult failure(String message) {
        return new CalcResult(null, null, List.of(), false, message);
    }

    /** 是否可计算（ChatHandler 判降级） */
    public boolean isCalculable() {
        return calculable;
    }
}
