package com.yizhaoqi.smartpai.service.calc;

/**
 * 意图分类结果（模块05）
 *
 * CALC：确定性计算问题（走 NL2Program + Python 沙箱执行）；
 * QA：普通问答（走 RAG 检索 + LLM 生成）。
 *
 * 主控裁决 #3：分类次数恒为 1（ChatHandler 单点调用 CalcService.classify）。
 */
public enum CalcIntent {
    /** 确定性计算：比率/勾稽/跨表数值推理 */
    CALC,

    /** 普通问答 */
    QA
}
