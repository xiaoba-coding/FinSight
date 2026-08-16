<script setup lang="ts">
import { VueMarkdownIt } from 'vue-markdown-shiki';
import { fetchDownloadUrl, fetchPreview } from '@/service/api';
import { formatDate } from '@/utils/common';
import { $t } from '@/locales';
import CitationBadges from './citation-badges.vue';
import CalcPanel from './calc-panel.vue';
defineOptions({ name: 'ChatMessage' });

const props = defineProps<{ msg: Api.Chat.Message }>();

const authStore = useAuthStore();
const appStore = useAppStore();
const evidenceDrawerVisible = ref(false);
const selectedCitation = ref<Api.Chat.Citation>();

function handleCopy(content: string) {
  navigator.clipboard.writeText(content);
  window.$message?.success($t('chat.copySuccess'));
}

const chatStore = useChatStore();
const { analysisReports } = storeToRefs(chatStore);

// 存储文件名和对应的事件处理
const sourceFiles = ref<Array<{ fileName: string; id: string }>>([]);

// 处理来源文件链接的函数
function processSourceLinks(text: string): string {
  // 匹配 (来源#数字: 文件名) 的正则表达式
  const sourcePattern = /\(来源#(\d+):\s*([^)]+)\)/g;

  return text.replace(sourcePattern, (_match, sourceNum, fileName) => {
    // 为文件名创建可点击的链接
    const linkClass = 'source-file-link';
    const encodedFileName = encodeURIComponent(fileName.trim());
    const fileId = `source-file-${sourceFiles.value.length}`;

    // 存储文件信息
    sourceFiles.value.push({
      fileName: encodedFileName,
      id: fileId
    });

    return `(来源#${sourceNum}: <span class="${linkClass}" data-file-id="${fileId}">${fileName}</span>)`;
  });
}

const content = computed(() => {
  chatStore.scrollToBottom?.();
  const rawContent = (props.msg.content ?? '').replace(
    /\n*\[FINSIGHT_SCOPE_START\][\s\S]*?\[FINSIGHT_SCOPE_END\]\s*$/,
    ''
  );

  // 双轨：有结构化 citations 时隐藏旧"来源#n"正则解析（由角标替代），否则保留旧正则降级
  if (props.msg.role === 'assistant' && !props.msg.citations?.length) {
    return processSourceLinks(rawContent);
  }

  return rawContent;
});

/**
 * 兼容后端旧版正文引用：[来源#n: 文件名(第x页表)]。
 * 新版 citation 帧优先；旧版通过当前分析范围补齐 fileMd5，使证据抽屉和原文定位仍可用。
 */
const effectiveCitations = computed<Api.Chat.Citation[]>(() => {
  if (props.msg.citations?.length) return props.msg.citations;
  if (props.msg.role !== 'assistant') return [];

  const citations: Api.Chat.Citation[] = [];
  const pattern = /\[来源#(\d+):\s*(.+?)\((?:第)?(\d+)页(表|文本)?\)\]/g;
  let match: RegExpExecArray | null = pattern.exec(props.msg.content ?? '');
  while (match) {
    const fileName = match[2].trim();
    const report = analysisReports.value.find(item => item.fileName === fileName);
    citations.push({
      chunkId: -Number(match[1]),
      fileMd5: report?.fileMd5 ?? '',
      fileName,
      pageNo: Number(match[3]),
      blockType: match[4] === '表' ? 'table' : 'paragraph',
      snippet: '',
      score: 0
    });
    match = pattern.exec(props.msg.content ?? '');
  }

  return citations;
});

async function handleCitationInspect(citation: Api.Chat.Citation) {
  // 新消息直接使用 WS/历史中持久化的 snippet。旧消息按文件+页码懒加载原文。
  selectedCitation.value = { ...citation };
  evidenceDrawerVisible.value = true;
  if (citation.snippet || !citation.fileMd5 || citation.pageNo < 1) return;

  const { error, data } = await fetchPreview({
    fileMd5: citation.fileMd5,
    pageNo: citation.pageNo,
    blockType: citation.blockType
  });
  if (!error && data?.snippet && selectedCitation.value) {
    selectedCitation.value = { ...selectedCitation.value, snippet: data.snippet };
  }
}

// 处理内容点击事件（事件委托）
function handleContentClick(event: MouseEvent) {
  const target = event.target as HTMLElement;

  // 检查点击的是否是文件链接
  if (target.classList.contains('source-file-link')) {
    const fileId = target.getAttribute('data-file-id');
    if (fileId) {
      const file = sourceFiles.value.find(f => f.id === fileId);
      if (file) {
        handleSourceFileClick(file.fileName);
      }
    }
  }
}

// 处理来源文件点击事件
async function handleSourceFileClick(fileName: string) {
  // 无文件名（如评测数据无 file_upload 记录）：提示无原文可查看，不发无效请求
  if (!fileName) {
    window.$message?.error($t('chat.noOriginal'));
    return;
  }

  const decodedFileName = decodeURIComponent(fileName);
  console.log('点击了来源文件:', decodedFileName);

  try {
    window.$message?.loading($t('chat.downloadLoading', { name: decodedFileName }), {
      duration: 0,
      closable: false
    });

    // 调用文件下载接口
    const { error, data } = await fetchDownloadUrl(decodedFileName, authStore.token);

    window.$message?.destroyAll();

    if (error) {
      window.$message?.error($t('chat.downloadFailed', { name: decodedFileName }));
      return;
    }

    if (data?.downloadUrl) {
      // 在新窗口打开下载链接
      window.open(data.downloadUrl, '_blank');
      window.$message?.success($t('chat.downloadSuccess', { name: decodedFileName }));
    } else {
      window.$message?.error($t('chat.noDownloadUrl'));
    }
  } catch (err) {
    window.$message?.destroyAll();
    console.error('文件下载失败:', err);
    window.$message?.error($t('chat.downloadFailed', { name: decodedFileName }));
  }
}

/**
 * 打开引用原文（citation-badges 点击回调）
 *
 * 调 GET /api/v1/documents/preview?fileMd5=&pageNo= 获取 previewUrl， window.open(previewUrl#page=N) 按物理页（1 基，与
 * blocks[].pageNo 同源）定位； previewUrl 缺失或请求异常时降级为下载原文件（handleSourceFileClick）
 */
async function handleCitationPreview(citation: Api.Chat.Citation) {
  try {
    const { error, data } = await fetchPreview({ fileMd5: citation.fileMd5, pageNo: citation.pageNo });
    if (error) throw new Error(error.message || '预览请求失败');
    if (data?.previewUrl) {
      // 打开原文并按物理页定位（#page=N 为物理 1 基页）
      window.open(`${data.previewUrl}#page=${citation.pageNo}`, '_blank');
      return;
    }
    // previewUrl 缺失时降级为下载原文件
    await handleSourceFileClick(citation.fileName);
  } catch (err) {
    console.error('打开引用原文失败，降级为下载:', err);
    await handleSourceFileClick(citation.fileName);
  }
}
</script>

<template>
  <div class="group mb-6 flex-col gap-2">
    <!-- 用户消息：右对齐，头像在右侧 -->
    <div v-if="msg.role === 'user'" class="flex flex-row-reverse items-start gap-3">
      <NAvatar class="shrink-0 bg-success">
        <SvgIcon icon="ph:user-circle" class="text-icon-large color-white" />
      </NAvatar>
      <div class="flex-col items-end gap-1">
        <div class="flex items-center gap-2">
          <NText class="text-3 color-gray-400">{{ formatDate(msg.timestamp) }}</NText>
          <NText class="text-13px font-bold">{{ authStore.userInfo.username }}</NText>
        </div>
        <NText v-if="msg.status === 'pending'" class="color-gray-400 italic">{{ $t('chat.serverBusy') }}</NText>
        <NText v-else-if="msg.status === 'error'" class="color-red-400 italic">{{ $t('chat.serverBusy') }}</NText>
        <div
          v-else
          class="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-tr-md bg-[#f4f4f4] px-4 py-2.5 text-14px leading-6 dark:bg-[#2f2f2f]"
        >
          {{ content }}
        </div>
      </div>
    </div>

    <!-- AI 消息：左对齐，不重复侧栏品牌 Logo -->
    <div v-else class="flex items-start gap-3">
      <NAvatar class="shrink-0 bg-primary">
        <SvgIcon icon="solar:chat-round-dots-line-duotone" class="text-5 color-white" />
      </NAvatar>
      <div class="min-w-0 flex-col flex-1">
        <div class="flex items-center gap-2">
          <NText class="text-13px font-bold">{{ $t('chat.assistantName') }}</NText>
          <NText class="text-3 color-gray-400">{{ formatDate(msg.timestamp) }}</NText>
        </div>
        <NText v-if="msg.status === 'pending'" class="mt-2">
          <icon-eos-icons:three-dots-loading class="text-8" />
        </NText>
        <NText v-else-if="msg.status === 'error'" class="mt-2 color-red-400 italic">{{ $t('chat.serverBusy') }}</NText>
        <div v-else class="analysis-result mt-2" @click="handleContentClick">
          <div class="mb-1 flex items-center gap-2">
            <SvgIcon icon="solar:chart-square-bold-duotone" class="text-4 color-primary" />
            <span class="text-12px color-primary font-600">{{ $t('chat.analysisConclusion') }}</span>
          </div>
          <p class="analysis-basis">{{ $t('chat.analysisBasis') }}</p>
          <div class="financial-analysis-content text-14px leading-6">
            <VueMarkdownIt :content="content" />
          </div>
        </div>

        <!-- 先给出计算过程，再给出可追溯原文，形成结论→计算→证据的阅读层级 -->
        <section v-if="msg.calcSteps?.length" class="evidence-section mt-3">
          <div class="evidence-title">
            <SvgIcon icon="solar:calculator-minimalistic-bold-duotone" />
            <span>{{ $t('chat.calculationEvidence') }}</span>
          </div>
          <CalcPanel :calc-steps="msg.calcSteps" :calc-result="msg.calcResult" :calc-unit="msg.calcUnit" />
        </section>
        <section v-if="effectiveCitations.length" class="evidence-section mt-3">
          <div class="evidence-title">
            <SvgIcon icon="solar:documents-bold-duotone" />
            <span>{{ $t('chat.citationEvidence') }} · {{ effectiveCitations.length }}</span>
          </div>
          <CitationBadges :citations="effectiveCitations" @inspect="handleCitationInspect" />
        </section>

        <!-- 复制按钮：hover 显示 -->
        <div class="mt-1 h-7 flex items-center">
          <NButton
            quaternary
            size="tiny"
            class="opacity-0 transition-opacity group-hover:opacity-100"
            :title="$t('chat.copySuccess')"
            @click="handleCopy(msg.content)"
          >
            <template #icon>
              <icon-mynaui:copy class="text-14px" />
            </template>
          </NButton>
        </div>
      </div>
    </div>

    <NDrawer v-model:show="evidenceDrawerVisible" placement="right" :width="appStore.isMobile ? '92%' : 440">
      <NDrawerContent :title="$t('chat.evidenceDrawerTitle')" closable>
        <article v-if="selectedCitation" class="flex flex-col gap-5">
          <div class="rounded-3 bg-primary/6 p-4">
            <div class="mb-2 flex items-start gap-2">
              <SvgIcon icon="solar:document-text-bold-duotone" class="mt-0.5 shrink-0 text-5 color-primary" />
              <div class="min-w-0">
                <div class="break-words text-14px font-600">{{ selectedCitation.fileName }}</div>
                <div class="mt-1 text-12px color-gray-500">
                  {{ $t('chat.evidencePage', { page: selectedCitation.pageNo }) }} ·
                  {{ $t(selectedCitation.blockType === 'table' ? 'chat.citationTable' : 'chat.citationText') }}
                </div>
              </div>
            </div>
            <NTag v-if="Number(selectedCitation.score) > 0" size="small" :bordered="false">
              {{ $t('chat.relevanceScore') }} {{ Number(selectedCitation.score).toFixed(2) }}
            </NTag>
          </div>

          <section v-if="selectedCitation.headingPath">
            <h3 class="evidence-drawer-heading">{{ $t('chat.evidenceLocation') }}</h3>
            <p class="m-0 text-13px color-gray-600 leading-6 dark:color-gray-300">
              {{ selectedCitation.headingPath }}
            </p>
          </section>

          <section>
            <h3 class="evidence-drawer-heading">{{ $t('chat.evidenceExcerpt') }}</h3>
            <blockquote
              class="m-0 border-l-3 border-primary/45 bg-gray-50 px-4 py-3 text-13px leading-6 dark:bg-white/5"
            >
              {{ selectedCitation.snippet || $t('chat.noEvidenceExcerpt') }}
            </blockquote>
          </section>

          <NButton type="primary" size="large" class="min-h-44px" @click="handleCitationPreview(selectedCitation)">
            <template #icon>
              <SvgIcon icon="solar:square-arrow-right-up-bold-duotone" />
            </template>
            {{ $t('chat.openOriginalAtPage') }}
          </NButton>
        </article>
      </NDrawerContent>
    </NDrawer>
  </div>
</template>

<style scoped lang="scss">
.analysis-result {
  border-left: 3px solid rgb(var(--primary-color));
  border-radius: 0 10px 10px 0;
  background: rgba(var(--primary-color), 0.035);
  padding: 12px 16px;
}

.analysis-basis {
  margin: 0 0 8px;
  color: #8a8a8a;
  font-size: 11px;
  line-height: 1.5;
}

.evidence-section {
  border-top: 1px solid rgba(128, 128, 128, 0.18);
  padding-top: 10px;
}

.evidence-title {
  margin-bottom: 8px;
  display: flex;
  align-items: center;
  gap: 6px;
  color: #737373;
  font-size: 12px;
  font-weight: 600;
}

.evidence-drawer-heading {
  margin: 0 0 8px;
  color: #737373;
  font-size: 12px;
  font-weight: 600;
}

:deep(.financial-analysis-content) {
  font-variant-numeric: tabular-nums;

  h1,
  h2,
  h3 {
    margin: 18px 0 8px;
    color: inherit;
    font-weight: 650;
    line-height: 1.4;
  }

  h1 {
    font-size: 18px;
  }
  h2 {
    font-size: 16px;
  }
  h3 {
    font-size: 14px;
  }

  table {
    margin: 12px 0;
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }

  th,
  td {
    border: 1px solid rgba(128, 128, 128, 0.25);
    padding: 7px 10px;
    text-align: right;
  }

  th {
    background: rgba(var(--primary-color), 0.07);
    font-weight: 600;
  }

  th:first-child,
  td:first-child {
    text-align: left;
  }

  strong {
    color: rgb(var(--primary-color));
  }
}

:deep(.source-file-link) {
  color: #1890ff;
  cursor: pointer;
  text-decoration: underline;
  transition: color 0.2s;

  &:hover {
    color: #40a9ff;
    text-decoration: none;
  }

  &:active {
    color: #096dd9;
  }
}
</style>
