<script setup lang="ts">
/**
 * 计算过程折叠面板组件
 *
 * 用途：渲染 WS calc 帧下发的财务计算过程。NCollapse 折叠面板，头部展示"计算结果: {{result}}{{unit}}"（整体单位），
 * body 逐行展示每步 {{step}} = {{value}}{{unit}}（逐步单位随 step 显示）；结果整体单位单独一行标注。
 * 由父组件在存在 calcSteps 时挂载（v-if="msg.calcSteps?.length"），无 calc 事件时不残留占位。
 *
 * props:
 *   calcSteps: Api.Chat.CalcStep[] —— 计算过程步骤（WS calc 帧 steps）
 *   calcResult?: number | null —— 计算结果（计算失败时为 null）
 *   calcUnit?: string —— 结果整体单位（如 "%"）
 */
import { $t } from '@/locales';

interface Props {
  /** 计算过程步骤（WS calc 帧 steps）；可选以兼容消息字段缺失 */
  calcSteps?: Api.Chat.CalcStep[];
  /** 计算结果（计算失败时为 null） */
  calcResult?: number | null;
  /** 结果整体单位（如 "%"） */
  calcUnit?: string;
}

const props = defineProps<Props>();

/** 结果展示：null/undefined 显示 "-"，其余原样展示（保留后端精度） */
const displayResult = computed(() => (props.calcResult == null ? '-' : String(props.calcResult)));
</script>

<template>
  <NCollapse class="calc-panel" :default-expanded-names="['calc']">
    <NCollapseItem name="calc" :title="`${$t('chat.calcResult')}: ${displayResult}${props.calcUnit || ''}`">
      <!-- 逐步骤渲染：第 n 步: step = value unit（逐步单位随 step 显示） -->
      <div v-for="(s, i) in props.calcSteps || []" :key="i" class="flex gap-2 py-1 text-12px leading-5">
        <span class="shrink-0 color-gray-500">{{ $t('chat.calcStep', { n: i + 1 }) }}:</span>
        <span>{{ s.step }} = {{ s.value == null ? '-' : s.value }}{{ s.unit || '' }}</span>
      </div>
      <!-- 结果整体单位（与逐步单位区分） -->
      <div v-if="props.calcUnit" class="mt-1 border-t border-dashed pt-1 text-12px color-gray-500">
        {{ $t('chat.calcResultUnit') }}: {{ props.calcUnit }}
      </div>
    </NCollapseItem>
  </NCollapse>
</template>

<style scoped lang="scss">
.calc-panel {
  :deep(.n-collapse-item__header) {
    font-size: 12px;
    font-weight: 600;
  }
}
</style>
