<script setup lang="ts">
/**
 * 全局侧边栏（ChatGPT Web 风格单 Sidebar）
 *
 * 信息架构：顶部 FinSight 品牌 → 新建会话 → 一级导航 → 历史会话列表 → 底部用户区。 设计遵循 Minimalism & Swiss Style：清晰层级、充足留白、单一主色 #6366f1。
 */
import { useRoute, useRouter } from 'vue-router';
import type { DropdownOption } from 'naive-ui';
import dayjs from 'dayjs';
import { useAuthStore } from '@/store/modules/auth';
import { useSvgIcon } from '@/hooks/common/icon';
import { $t } from '@/locales';

defineOptions({
  name: 'AppSidebar'
});

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();
const chatStore = useChatStore();
const { conversations, currentConversationId, canCreateConversation, creatingConversation } = storeToRefs(chatStore);
const { SvgIconVNode } = useSvgIcon();

/** 一级导航项 */
const navItems = computed(() => [
  {
    label: $t('route.chat'),
    path: '/chat',
    icon: 'solar:chat-round-call-line-duotone'
  },
  {
    label: $t('route.knowledge-base'),
    path: '/knowledge',
    icon: 'solar:folder-line-duotone'
  },
  {
    label: $t('route.personal-center'),
    path: '/profile',
    icon: 'solar:user-circle-line-duotone'
  }
]);

/** 底部用户下拉菜单 */
const userOptions = computed<DropdownOption[]>(() => [
  {
    label: $t('common.userInfo'),
    key: 'profile',
    icon: SvgIconVNode({ icon: 'solar:user-circle-line-duotone' })
  },
  {
    label: $t('common.settings'),
    key: 'settings',
    icon: SvgIconVNode({ icon: 'solar:settings-linear' })
  },
  {
    type: 'divider',
    key: 'divider'
  },
  {
    label: $t('common.logout'),
    key: 'logout',
    icon: SvgIconVNode({ icon: 'solar:logout-2-line-duotone' })
  }
]);

onMounted(() => {
  chatStore.loadConversations();
});

function isActive(path: string) {
  return route.path === path || route.path.startsWith(`${path}/`);
}

function navigate(path: string) {
  router.push(path);
}

function displayConversationTitle(title: string) {
  return ['新会话', 'New Conversation', 'New conversation'].includes(title) ? $t('chat.newConversationTitle') : title;
}

function getConversationMeta(title: string) {
  const stockCode = title.match(/\b[036]\d{5}\b/)?.[0];
  const year = title.match(/(?:19|20)\d{2}/)?.[0];
  const reportType = title.match(/年度报告|年报|半年度报告|半年报|一季报|三季报|季度报告/)?.[0];
  const parts = [stockCode, year, reportType].filter(Boolean);

  return parts.length ? parts.join(' · ') : $t('chat.analysisType');
}

async function handleCreateConversation() {
  const created = await chatStore.createConversation();
  if (created) await router.push('/chat');
}

async function handleSwitchConversation(id: string) {
  await chatStore.switchConversation(id);
  await router.push('/chat');
}

function handleDeleteConversation(id: string) {
  window.$dialog?.warning({
    title: $t('chat.deleteConversation'),
    content: $t('chat.deleteConversationConfirm'),
    positiveText: $t('common.confirm'),
    negativeText: $t('common.cancel'),
    onPositiveClick: () => chatStore.deleteConversation(id)
  });
}

function handleUserAction(key: string) {
  if (key === 'profile') {
    router.push('/profile');
  } else if (key === 'settings') {
    router.push({ path: '/profile', query: { section: 'settings' } });
  } else if (key === 'logout') {
    authStore.logout();
  }
}
</script>

<template>
  <div class="h-full min-h-0 flex flex-col bg-white dark:bg-[#171717]">
    <!-- 顶部品牌：FinSight（Logo 只出现一次） -->
    <div class="h-14 flex shrink-0 items-center gap-2.5 px-4">
      <SystemLogo class="text-26px color-[#6366f1]" />
      <div class="min-w-0 flex flex-col leading-tight">
        <span class="truncate text-15px font-bold">{{ $t('system.title') }}</span>
        <span class="truncate text-11px color-gray-400">{{ $t('system.desc') }}</span>
      </div>
    </div>

    <!-- 新建会话按钮（ChatGPT New chat 风格） -->
    <div class="shrink-0 px-3 pb-2">
      <button
        type="button"
        :disabled="!canCreateConversation || creatingConversation"
        :title="!canCreateConversation ? $t('chat.emptyConversationExists') : undefined"
        class="min-h-44px w-full flex items-center gap-2 rounded-10px bg-[#f5f5f7] px-3 py-2.5 text-13px font-medium transition-colors disabled:cursor-not-allowed active:bg-[#e5e5ea] dark:bg-[#2a2a2a] hover:bg-[#ececf1] disabled:opacity-55 dark:hover:bg-[#353535]"
        @click="handleCreateConversation"
      >
        <icon-eos-icons:loading v-if="creatingConversation" class="text-16px" />
        <icon-ic-round-add v-else class="text-16px" />
        <span>{{ $t('chat.newConversation') }}</span>
      </button>
    </div>

    <!-- 一级导航区：flex-col + gap 明确间距，杜绝按钮重叠 -->
    <nav class="flex flex-col shrink-0 gap-1 px-3 py-1" :aria-label="$t('common.navigation')">
      <button
        v-for="item in navItems"
        :key="item.path"
        type="button"
        class="min-h-44px w-full flex items-center gap-2.5 rounded-8px px-3 py-2.5 text-left text-13px transition-colors"
        :class="
          isActive(item.path)
            ? 'bg-[#eef2ff] color-[#4f46e5] dark:bg-[#312e81] dark:color-[#c7d2fe]'
            : 'hover:bg-[#f5f5f7] dark:hover:bg-[#2a2a2a]'
        "
        @click="navigate(item.path)"
      >
        <SvgIcon :icon="item.icon" class="text-16px" />
        <span>{{ item.label }}</span>
      </button>
    </nav>

    <!-- 聊天历史区域（随内容滚动） -->
    <section class="mt-2 min-h-0 flex flex-col flex-1 border-t border-[#f0f0f0] pt-3 dark:border-[#2a2a2a]">
      <h2 class="shrink-0 px-5 pb-1 text-12px color-gray-400 font-semibold">
        {{ $t('chat.recentConversations') }}
      </h2>

      <NScrollbar class="min-h-0 flex-1 px-3">
        <div class="flex flex-col gap-0.5 pb-2">
          <button
            v-for="conversation in conversations"
            :key="conversation.conversationId"
            type="button"
            class="group min-h-48px w-full flex items-center gap-2 rounded-8px px-2.5 py-2 text-left text-13px transition-colors"
            :class="
              conversation.conversationId === currentConversationId
                ? 'bg-[#eef2ff] color-[#4f46e5] dark:bg-[#312e81] dark:color-[#c7d2fe]'
                : 'hover:bg-[#f5f5f7] dark:hover:bg-[#2a2a2a]'
            "
            @click="handleSwitchConversation(conversation.conversationId)"
          >
            <span class="min-w-0 flex flex-col flex-1 gap-0.5">
              <span class="truncate">{{ displayConversationTitle(conversation.title) }}</span>
              <span class="truncate text-11px color-gray-400">{{ getConversationMeta(conversation.title) }}</span>
            </span>
            <span v-if="conversation.createdAt" class="shrink-0 text-11px opacity-45">
              {{ dayjs(conversation.createdAt).format('MM-DD') }}
            </span>
            <NButton
              text
              size="tiny"
              class="shrink-0 opacity-0 transition-opacity focus:opacity-100 group-hover:opacity-100"
              :aria-label="$t('chat.deleteConversation')"
              @click.stop="handleDeleteConversation(conversation.conversationId)"
            >
              <template #icon>
                <icon-ic-round-close class="text-icon" />
              </template>
            </NButton>
          </button>

          <NEmpty v-if="!conversations.length" :description="$t('common.noData')" class="py-8" />
        </div>
      </NScrollbar>
    </section>

    <!-- 底部用户区（固定） -->
    <div class="shrink-0 border-t border-[#f0f0f0] px-3 py-3 dark:border-[#2a2a2a]">
      <NDropdown :options="userOptions" trigger="click" @select="handleUserAction">
        <button
          type="button"
          class="w-full flex items-center gap-2.5 rounded-8px px-2.5 py-2 text-left transition-colors hover:bg-[#f5f5f7] dark:hover:bg-[#2a2a2a]"
        >
          <NAvatar size="small" class="shrink-0 bg-[#16a34a]">
            <SvgIcon icon="ph:user-circle" class="text-15px color-white" />
          </NAvatar>
          <span class="min-w-0 flex-1 truncate text-13px">{{ authStore.userInfo.username }}</span>
          <icon-ic-round-keyboard-arrow-down class="shrink-0 text-14px opacity-50" />
        </button>
      </NDropdown>
    </div>
  </div>
</template>

<style scoped></style>
