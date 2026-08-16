<script setup lang="ts">
/**
 * 引用溯源角标组件
 *
 * 用途：渲染问答引用的来源角标（{{pageNo}}·{{表格/文本}}），hover 弹出 NPopover 展示命中片段 （snippet ≤200 字，06 截取下发），并以 hitTerms 对 snippet 做包含匹配生成
 * <mark> 高亮（无 hitTerms 不高亮）； 点击角标向父组件派发 preview 事件，由父组件调 /api/v1/documents/preview 打开原文物理页。
 *
 * props: citations: Api.Chat.Citation[] —— 引用溯源条目（06 按 chunkId 去重、score 降序、上限 5） emits: preview(citation) —— 点击角标，携带完整
 * citation 供父组件打开原文
 */
import { $t } from '@/locales';

interface Props {
  /** 引用溯源条目（06 按 chunkId 去重、score 降序、上限 5）；可选以兼容消息字段缺失 */
  citations?: Api.Chat.Citation[];
}

interface Emits {
  (e: 'inspect', citation: Api.Chat.Citation): void;
}

const props = defineProps<Props>();
const emit = defineEmits<Emits>();

/** HTML 转义，防止 snippet 中的特殊字符破坏结构（XSS 防御） */
function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** 转义正则特殊字符，保证命中词可安全参与正则匹配 */
function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * 生成高亮后的 snippet HTML
 *
 * 以 hitTerms 对 snippet 做包含匹配（大小写不敏感）生成 <mark>； 未命中的片段整体转义、命中的片段转义后包 <mark>，避免实体被二次替换； 无 hitTerms 或命中词为空时不高亮，原样返回转义文本
 */
function highlightSnippet(citation: Api.Chat.Citation): string {
  const snippet = citation.snippet || '';
  const hitTerms = (citation.hitTerms || []).filter(Boolean);
  if (!hitTerms.length) return escapeHtml(snippet);

  // 组合所有命中词为单个正则，一次完成包含匹配
  const pattern = new RegExp(hitTerms.map(escapeRegExp).join('|'), 'gi');
  let lastIndex = 0;
  let html = '';

  snippet.replace(pattern, (match: string, offset: number) => {
    // 转义命中词之前的未命中片段
    html += escapeHtml(snippet.slice(lastIndex, offset));
    // 命中片段转义后以 <mark> 高亮
    html += `<mark>${escapeHtml(match)}</mark>`;
    lastIndex = offset + match.length;
    return match;
  });
  // 转义剩余未命中片段
  html += escapeHtml(snippet.slice(lastIndex));
  return html;
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-2">
    <NPopover v-for="c in props.citations || []" :key="c.chunkId" trigger="hover" placement="top">
      <template #trigger>
        <!-- 角标：页码 · 块类型（表格/文本），点击打开原文 -->
        <span
          class="citation-badge cursor-pointer select-none"
          role="button"
          :title="c.headingPath || c.fileName"
          tabindex="0"
          :aria-label="$t('chat.inspectEvidence', { page: c.pageNo })"
          @click="emit('inspect', c)"
          @keydown.enter="emit('inspect', c)"
          @keydown.space.prevent="emit('inspect', c)"
        >
          {{ c.pageNo }}·{{ $t(c.blockType === 'table' ? 'chat.citationTable' : 'chat.citationText') }}
        </span>
      </template>
      <div class="max-w-360px text-12px">
        <div class="mb-1 flex items-center justify-between gap-2 color-gray-500">
          <span class="truncate">{{ c.fileName }}</span>
          <span v-if="Number(c.score) > 0" class="shrink-0">score: {{ Number(c.score).toFixed(2) }}</span>
        </div>
        <div v-if="c.headingPath" class="mb-1 truncate color-gray-500">{{ c.headingPath }}</div>
        <!-- 命中片段：hitTerms 命中词以 <mark> 高亮（无 hitTerms 不高亮） -->
        <div class="leading-5" v-html="highlightSnippet(c)" />
        <div class="mt-1 color-primary">{{ $t('chat.openOriginal') }}</div>
      </div>
    </NPopover>
  </div>
</template>

<style scoped lang="scss">
.citation-badge {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  font-size: 12px;
  line-height: 20px;
  color: rgb(var(--primary-color));
  background-color: rgb(var(--primary-color) / 10%);
  border: 1px solid rgb(var(--primary-color) / 30%);
  border-radius: 4px;
  transition: all 0.2s;

  &:hover {
    color: #fff;
    background-color: rgb(var(--primary-color));
  }
}

:deep(mark) {
  padding: 0 2px;
  color: inherit;
  background-color: #ffe58f;
  border-radius: 2px;
}
</style>
