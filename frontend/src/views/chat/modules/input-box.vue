<script setup lang="ts">
import { fetchWebSocketToken } from '@/service/api';
import { useChatStream } from '@/hooks/business/use-chat-stream';
import { $t } from '@/locales';
const chatStore = useChatStore();
const { input, list, wsStatus, wsData } = storeToRefs(chatStore);

// WS 流式事件解析（start/status/chunk/citation/calc/completion/error）抽到 composable
useChatStream(list, wsData);

const latestMessage = computed(() => {
  return list.value[list.value.length - 1] ?? {};
});

const isSending = computed(() => {
  return (
    latestMessage.value?.role === 'assistant' && ['loading', 'pending'].includes(latestMessage.value?.status || '')
  );
});

const sendable = computed(
  () => (!input.value.message && !isSending) || ['CLOSED', 'CONNECTING'].includes(wsStatus.value)
);

const handleSend = async () => {
  //  判断是否正在发送, 如果发送中，则停止ai继续响应
  if (isSending.value) {
    const { error, data } = await fetchWebSocketToken();
    if (error) return;

    chatStore.wsSend(JSON.stringify({ type: 'stop', _internal_cmd_token: data.cmdToken }));

    list.value[list.value.length - 1].status = 'finished';
    if (!latestMessage.value.content) list.value.pop();
    return;
  }

  const userMessage = input.value.message;
  list.value.push({
    content: userMessage,
    role: 'user'
  });
  chatStore.wsSend(chatStore.buildScopedMessage(userMessage));
  list.value.push({
    content: '',
    role: 'assistant',
    status: 'pending'
  });
  input.value.message = '';
};

const inputRef = ref();
// 手动插入换行符（确保所有浏览器兼容）
const insertNewline = () => {
  const textarea = inputRef.value;
  const start = textarea.selectionStart;
  const end = textarea.selectionEnd;

  // 在光标位置插入换行符
  input.value.message = `${input.value.message.substring(0, start)}\n${input.value.message.substring(end)}`;

  // 更新光标位置（在插入的换行符之后）
  nextTick(() => {
    textarea.selectionStart = start + 1;
    textarea.selectionEnd = start + 1;
    textarea.focus(); // 确保保持焦点
  });
};

// ctrl + enter 换行
// enter 发送
const handShortcut = (e: KeyboardEvent) => {
  if (e.key === 'Enter') {
    e.preventDefault();

    if (!e.shiftKey && !e.ctrlKey) {
      handleSend();
    } else insertNewline();
  }
};
</script>

<template>
  <!-- ChatGPT 风格输入框：居中窄化、圆角、hover 边框 -->
  <div class="shrink-0 px-4 pb-4">
    <div class="mx-auto max-w-768px w-full">
      <div
        class="border border-[#d9d9d9] rounded-2xl bg-white shadow-sm transition-shadow dark:border-[#3e3e3e] dark:bg-[#1c1c1c] focus-within:shadow-md"
      >
        <textarea
          ref="inputRef"
          v-model.trim="input.message"
          :placeholder="$t('chat.placeholder')"
          class="min-h-12 w-full resize-none bg-transparent px-4 pt-3.5 text-14px color-#333 leading-6 caret-[rgb(var(--primary-color))] outline-none dark:color-#f1f1f1"
          @keydown="handShortcut"
        />
        <div class="flex items-center justify-between px-3 pb-2.5">
          <div class="flex items-center text-14px color-gray-400">
            <NText class="text-12px">{{ $t('chat.wsStatus') }}</NText>
            <icon-eos-icons:loading v-if="wsStatus === 'CONNECTING'" class="color-yellow" />
            <icon-fluent:plug-connected-checkmark-20-filled v-else-if="wsStatus === 'OPEN'" class="color-green" />
            <icon-tabler:plug-connected-x v-else class="color-red" />
          </div>
          <NButton :disabled="sendable" strong circle type="primary" @click="handleSend">
            <template #icon>
              <icon-material-symbols:stop-rounded v-if="isSending" />
              <icon-guidance:send v-else />
            </template>
          </NButton>
        </div>
      </div>
      <p class="mt-2 text-center text-12px color-gray-400">
        {{ $t('chat.enterToSend') }} · {{ $t('chat.shiftEnterNewline') }}
      </p>
    </div>
  </div>
</template>

<style scoped></style>
