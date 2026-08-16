package com.yizhaoqi.smartpai.service;

import org.springframework.stereotype.Component;

/**
 * ES 索引路由（模块03）
 *
 * 蓝绿升级预留：重建窗口期写入 knowledge_base_v2 物理索引，正常期写入别名 knowledge_base。
 * 检索侧通过 {@link #isRebuilding()} 降级（仅 textContent+isPublic，跳过规则加分与精排）。
 *
 * M1 阶段采用"删除重建"简化方案（数据可清），本类保留蓝绿扩展点，M2 升级为 v1/v2 蓝绿切换。
 */
@Component
public class IndexRouter {

    /** 是否处于重建窗口期（volatile 保证多线程可见） */
    private volatile boolean rebuilding = false;

    /** 当前写入目标索引 */
    public String current() {
        return rebuilding ? "knowledge_base_v2" : "knowledge_base";
    }

    /** 是否处于重建窗口期（检索降级依据） */
    public boolean isRebuilding() {
        return rebuilding;
    }

    /** 设置重建状态（由 EsReindexTask/EsIndexInitializer 调用） */
    public void setRebuilding(boolean rebuilding) {
        this.rebuilding = rebuilding;
    }
}
