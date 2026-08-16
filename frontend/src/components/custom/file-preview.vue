<script setup lang="ts">
import { ref, watch } from 'vue';
import { NButton, NSpin } from 'naive-ui';
import { fetchDownloadUrl, fetchPreview } from '@/service/api';
import { getFileExt } from '@/utils/common';
import SvgIcon from '@/components/custom/svg-icon.vue';
import { $t } from '@/locales';

interface Props {
  fileName: string;
  /** 文件 MD5（优先走新路径 fileMd5+pageNo，解决旧路径 userName 过滤 404） */
  fileMd5?: string;
  visible: boolean;
}

interface Emits {
  (e: 'close'): void;
}

const props = defineProps<Props>();
const emit = defineEmits<Emits>();

const loading = ref(false);
const downloading = ref(false);
const content = ref('');
const previewUrl = ref('');
const error = ref('');
const fileExtension = computed(() => getFileExt(props.fileName)?.toLowerCase() ?? '');
const isPdf = computed(() => fileExtension.value === 'pdf');
const isImage = computed(() => ['jpg', 'jpeg', 'png', 'gif'].includes(fileExtension.value));
const pdfPreviewUrl = computed(() => `${previewUrl.value}#toolbar=1&navpanes=0&view=FitH`);

// 获取文件图标
function getFileIcon(fileName: string) {
  const ext = getFileExt(fileName);
  if (ext) {
    const supportedIcons = ['pdf', 'doc', 'docx', 'txt', 'md', 'jpg', 'jpeg', 'png', 'gif'];
    return supportedIcons.includes(ext.toLowerCase()) ? ext : 'dflt';
  }
  return 'dflt';
}

// 监听文件名变化，加载预览内容
watch(
  () => props.fileName,
  async newFileName => {
    if (newFileName && props.visible) {
      await loadPreviewContent();
    }
  },
  { immediate: true }
);

// 监听可见性变化
watch(
  () => props.visible,
  async visible => {
    if (visible && props.fileName) {
      await loadPreviewContent();
    }
  }
);

// 加载预览内容：fileMd5 新路径优先，fileName+token 旧路径兜底
async function loadPreviewContent() {
  if (!props.fileName) return;

  loading.value = true;
  error.value = '';
  content.value = '';
  previewUrl.value = '';

  try {
    const token = localStorage.getItem('token') || undefined;
    const params = props.fileMd5 ? { fileMd5: props.fileMd5 } : { fileName: props.fileName, token };
    const { error: requestError, data } = await fetchPreview(params);

    if (requestError) {
      error.value = `${$t('kb.previewFailed')}：${requestError.message || $t('chat.unknownError')}`;
    } else if (data) {
      previewUrl.value = data.previewUrl || '';
      content.value = data.content || '';
      if ((isPdf.value || isImage.value) && !previewUrl.value) {
        error.value = `${$t('kb.previewFailed')}：${$t('chat.noDownloadUrl')}`;
      }
    }
  } catch (err: any) {
    error.value = `${$t('kb.previewFailed')}：${err.message || $t('kb.networkError')}`;
  } finally {
    loading.value = false;
  }
}

// 下载文件
async function downloadFile() {
  if (!props.fileName) return;

  downloading.value = true;

  try {
    const token = localStorage.getItem('token') || '';
    const { error: requestError, data } = await fetchDownloadUrl(props.fileName, token);

    if (requestError) {
      window.$message?.error(`${$t('kb.downloadFailed')}：${requestError.message || $t('chat.unknownError')}`);
    } else if (data) {
      // 使用预签名URL下载文件
      const link = document.createElement('a');
      link.href = data.downloadUrl;
      link.download = data.fileName;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      window.$message?.success($t('kb.downloadStarted'));
    }
  } catch (err: any) {
    window.$message?.error(`${$t('kb.downloadFailed')}：${err.message || $t('kb.networkError')}`);
  } finally {
    downloading.value = false;
  }
}

// 关闭预览
function closePreview() {
  emit('close');
}
</script>

<template>
  <div class="file-preview-container">
    <!-- 预览头部 -->
    <div class="preview-header">
      <div class="flex items-center gap-2">
        <SvgIcon :local-icon="getFileIcon(fileName)" class="text-16" />
        <span class="font-medium">{{ fileName }}</span>
      </div>
      <div class="flex items-center gap-2">
        <NButton size="small" :loading="downloading" @click="downloadFile">
          <template #icon>
            <icon-mdi-download />
          </template>
          {{ $t('kb.download') }}
        </NButton>
        <NButton size="small" @click="closePreview">
          <template #icon>
            <icon-mdi-close />
          </template>
        </NButton>
      </div>
    </div>

    <!-- 预览内容 -->
    <div class="preview-content">
      <template v-if="loading">
        <div class="h-full flex items-center justify-center">
          <NSpin size="large" />
        </div>
      </template>
      <template v-else-if="error">
        <div class="h-full flex flex-col items-center justify-center text-gray-500">
          <icon-mdi-alert-circle class="mb-4 text-48" />
          <p>{{ error }}</p>
        </div>
      </template>
      <template v-else>
        <iframe
          v-if="isPdf && previewUrl"
          :src="pdfPreviewUrl"
          :title="`${fileName} PDF ${$t('kb.filePreview')}`"
          class="pdf-preview-frame"
        />
        <div v-else-if="isImage && previewUrl" class="media-preview-wrapper">
          <img :src="previewUrl" :alt="fileName" class="max-h-full max-w-full object-contain" />
        </div>
        <div v-else class="content-wrapper">
          <pre class="preview-text">{{ content }}</pre>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped lang="scss">
.file-preview-container {
  @apply h-[76vh] min-h-500px flex flex-col bg-white border-l border-gray-200 dark:bg-[#212121] dark:border-gray-700;

  .preview-header {
    @apply flex items-center justify-between p-4 border-b border-gray-200 bg-gray-50 dark:bg-[#282828] dark:border-gray-700;
  }

  .preview-content {
    @apply flex-1 overflow-hidden;

    .content-wrapper {
      @apply h-full overflow-auto p-4;
    }

    .media-preview-wrapper {
      @apply h-full flex items-center justify-center bg-gray-100 p-4 dark:bg-[#181818];
    }

    .pdf-preview-frame {
      @apply h-full w-full border-0 bg-gray-100 dark:bg-[#181818];
    }

    .preview-text {
      @apply text-sm font-mono whitespace-pre-wrap break-words;
      font-family: 'Monaco', 'Menlo', 'Ubuntu Mono', monospace;
      line-height: 1.5;
      margin: 0;
    }
  }
}
</style>
