<script setup lang="ts">
import { NScrollbar } from 'naive-ui';
import { VueMarkdownItProvider } from 'vue-markdown-shiki';
import { fetchConversation } from '@/service/api';
import { $t } from '@/locales';
import ChatMessage from './chat-message.vue';

defineOptions({
  name: 'ChatList'
});

const chatStore = useChatStore();
const { input, list, currentConversationId } = storeToRefs(chatStore);

const analysisPrompts = computed(() => [
  { icon: 'solar:chart-2-bold-duotone', text: $t('chat.analysisPrompts.profitability') },
  { icon: 'solar:wallet-money-bold-duotone', text: $t('chat.analysisPrompts.cashFlow') },
  { icon: 'solar:buildings-2-bold-duotone', text: $t('chat.analysisPrompts.balanceSheet') },
  { icon: 'solar:link-circle-bold-duotone', text: $t('chat.analysisPrompts.statementLinkage') },
  { icon: 'solar:graph-up-bold-duotone', text: $t('chat.analysisPrompts.trend') },
  { icon: 'solar:shield-warning-bold-duotone', text: $t('chat.analysisPrompts.auditRisk') }
]);

function applyAnalysisPrompt(prompt: string) {
  input.value.message = prompt;
}

const loading = ref(false);
const scrollbarRef = ref<InstanceType<typeof NScrollbar>>();

watch(() => [...list.value], scrollToBottom);

function scrollToBottom() {
  setTimeout(() => {
    scrollbarRef.value?.scrollBy({
      top: 999999999999999,
      behavior: 'auto'
    });
  }, 100);
}

const range = ref<[number, number]>([dayjs().subtract(7, 'day').valueOf(), dayjs().add(1, 'day').valueOf()]);

const params = computed(() => {
  return {
    start_date: dayjs(range.value[0]).format('YYYY-MM-DD'),
    end_date: dayjs(range.value[1]).format('YYYY-MM-DD')
  };
});

watchEffect(() => {
  getList();
});

// 会话切换后重新拉取当前会话历史
watch(currentConversationId, () => {
  getList();
});

async function getList() {
  loading.value = true;
  const { error, data } = await fetchConversation(params.value);
  if (!error) {
    list.value = data;
  }
  loading.value = false;
}

onMounted(() => {
  chatStore.scrollToBottom = scrollToBottom;
});
</script>

<template>
  <Suspense>
    <NScrollbar ref="scrollbarRef" class="h-0 flex-auto">
      <div
        class="sticky top-0 z-1 flex justify-end border-b border-[#ededed] bg-white/95 px-5 py-2 backdrop-blur-sm dark:border-[#303030] dark:bg-[#212121]/95"
      >
        <NForm :model="params" label-placement="left" :show-feedback="false" inline>
          <NFormItem :label="$t('chat.timeLabel')" :show-feedback="false">
            <NDatePicker v-model:value="range" type="daterange" size="small" />
          </NFormItem>
        </NForm>
      </div>
      <NSpin :show="loading">
        <!-- ChatGPT 风格：消息流居中窄化 -->
        <div class="mx-auto max-w-768px w-full px-4 py-6">
          <VueMarkdownItProvider>
            <ChatMessage v-for="(item, index) in list" :key="index" :msg="item" />
            <div v-if="!list.length && !loading" class="mx-auto mt-18 max-w-680px px-2 pb-8">
              <div class="mb-6 text-center">
                <div
                  class="mx-auto mb-3 h-12 w-12 flex items-center justify-center rounded-3 bg-primary/10 color-primary"
                >
                  <SvgIcon icon="solar:document-text-bold-duotone" class="text-7" />
                </div>
                <h2 class="m-0 text-20px color-gray-800 font-600 dark:color-gray-100">
                  {{ $t('chat.analysisStarterTitle') }}
                </h2>
                <p class="mt-2 text-13px color-gray-500 dark:color-gray-400">
                  {{ $t('chat.analysisStarterDesc') }}
                </p>
              </div>
              <div class="grid grid-cols-2 gap-3 lt-sm:grid-cols-1">
                <button
                  v-for="prompt in analysisPrompts"
                  :key="prompt.text"
                  type="button"
                  class="min-h-13 flex cursor-pointer items-center gap-3 border border-gray-200 rounded-3 bg-white px-4 py-3 text-left text-13px color-gray-700 transition-all dark:border-gray-700 hover:border-primary/45 dark:bg-[#282828] hover:bg-primary/5 dark:color-gray-200 hover:color-primary focus-visible:outline-2 focus-visible:outline-primary dark:hover:border-primary/60 dark:hover:bg-primary/10"
                  @click="applyAnalysisPrompt(prompt.text)"
                >
                  <SvgIcon :icon="prompt.icon" class="shrink-0 text-5 color-primary" />
                  <span class="leading-5">{{ prompt.text }}</span>
                </button>
              </div>
            </div>
          </VueMarkdownItProvider>
        </div>
      </NSpin>
    </NScrollbar>
  </Suspense>
</template>

<style scoped lang="scss"></style>
