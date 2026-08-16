<script setup lang="ts">
import { fetchUploadList } from '@/service/api';
import { $t } from '@/locales';

defineOptions({ name: 'AnalysisContextBar' });

const chatStore = useChatStore();
const { input, analysisReports, analysisMode } = storeToRefs(chatStore);

const loading = ref(false);
const availableReports = ref<Api.KnowledgeBase.UploadTask[]>([]);
const selectedMd5s = computed({
  get: () => analysisReports.value.map(report => report.fileMd5),
  set: values => {
    const selected = values
      .slice(0, 2)
      .map(md5 => availableReports.value.find(report => report.fileMd5 === md5))
      .filter((report): report is Api.KnowledgeBase.UploadTask => Boolean(report));
    chatStore.setAnalysisReports(selected);
  }
});

const reportOptions = computed(() =>
  availableReports.value.map(report => ({
    label: report.fileName,
    value: report.fileMd5
  }))
);

const contextSummary = computed(() => {
  if (!analysisReports.value.length) return $t('chat.noReportSelected');
  return analysisReports.value.map(report => getReportIdentity(report.fileName)).join(' / ');
});

function getReportIdentity(fileName: string) {
  const company = fileName.split(/[：:]/)[0].replace(/\.pdf$/i, '');
  const year = fileName.match(/(?:19|20)\d{2}/)?.[0];
  const period = fileName.match(/半年度报告|年度报告|一季度报告|三季度报告/)?.[0];
  return [company, year, period].filter(Boolean).join(' · ');
}

function handleMode(mode: 'single' | 'compare') {
  chatStore.setAnalysisMode(mode);
}

function applyComparisonPrompt() {
  const names = analysisReports.value.map(report => getReportIdentity(report.fileName).split(' · ')[0]);
  input.value.message = $t('chat.comparisonPrompt', { companies: names.join('与') });
}

async function loadReports() {
  loading.value = true;
  try {
    const { error, data } = await fetchUploadList();
    if (error) return;
    availableReports.value = (data.data ?? [])
      .filter(report => report.parseStatus === 'success')
      .sort((a, b) => String(b.createdAt ?? '').localeCompare(String(a.createdAt ?? '')));

    // 首次进入默认使用最近上传的两份财报，跨路由返回时保留用户选择。
    if (!analysisReports.value.length) chatStore.setAnalysisReports(availableReports.value.slice(0, 2));
  } finally {
    loading.value = false;
  }
}

onMounted(loadReports);
</script>

<template>
  <section
    class="analysis-context-bar shrink-0 border-b border-gray-200 bg-white px-4 py-3 dark:border-gray-700 dark:bg-[#212121]"
  >
    <div class="mx-auto max-w-1100px flex items-center gap-4 lt-lg:flex-wrap">
      <div class="min-w-180px flex flex-1 items-center gap-3">
        <div class="h-9 w-9 flex shrink-0 items-center justify-center rounded-2 bg-primary/10 color-primary">
          <SvgIcon icon="solar:case-minimalistic-bold-duotone" class="text-5" />
        </div>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <span class="text-12px color-gray-700 font-600 dark:color-gray-200">{{ $t('chat.analysisScope') }}</span>
            <span class="h-1.5 w-1.5 rounded-full bg-green-500" />
          </div>
          <div class="truncate text-11px color-gray-500" :title="contextSummary">{{ contextSummary }}</div>
        </div>
      </div>

      <NSelect
        v-model:value="selectedMd5s"
        multiple
        filterable
        :loading="loading"
        :options="reportOptions"
        max-tag-count="responsive"
        :placeholder="$t('chat.selectReports')"
        class="w-360px lt-md:w-full"
      />

      <div
        class="flex items-center rounded-2 bg-gray-100 p-1 dark:bg-white/8"
        role="group"
        :aria-label="$t('chat.analysisMode')"
      >
        <button
          type="button"
          class="min-h-36px cursor-pointer rounded-1.5 px-3 text-12px transition-colors focus-visible:outline-2 focus-visible:outline-primary"
          :class="analysisMode === 'single' ? 'bg-white color-primary shadow-sm dark:bg-gray-700' : 'color-gray-500'"
          @click="handleMode('single')"
        >
          {{ $t('chat.singleReportMode') }}
        </button>
        <button
          type="button"
          :disabled="analysisReports.length < 2"
          class="min-h-36px cursor-pointer rounded-1.5 px-3 text-12px transition-colors disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-primary"
          :class="analysisMode === 'compare' ? 'bg-white color-primary shadow-sm dark:bg-gray-700' : 'color-gray-500'"
          @click="handleMode('compare')"
        >
          {{ $t('chat.compareMode') }}
        </button>
      </div>

      <NButton
        v-if="analysisMode === 'compare'"
        secondary
        type="primary"
        class="min-h-44px"
        :disabled="analysisReports.length < 2"
        @click="applyComparisonPrompt"
      >
        <template #icon><SvgIcon icon="solar:chart-2-bold-duotone" /></template>
        {{ $t('chat.generateComparisonQuestion') }}
      </NButton>
    </div>
  </section>
</template>

<style scoped>
@media (prefers-reduced-motion: reduce) {
  .analysis-context-bar * {
    transition-duration: 0.01ms !important;
  }
}
</style>
