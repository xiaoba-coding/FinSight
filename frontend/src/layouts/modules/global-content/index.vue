<script setup lang="ts">
import { useAppStore } from '@/store/modules/app';

defineOptions({
  name: 'GlobalContent'
});

interface Props {
  /** Show padding for content */
  showPadding?: boolean;
}

withDefaults(defineProps<Props>(), {
  showPadding: true
});

const appStore = useAppStore();
</script>

<template>
  <RouterView v-slot="{ Component, route }">
    <component
      :is="Component"
      v-if="Component && appStore.reloadFlag"
      :key="String(route.name)"
      :class="
        route.path === '/chat'
          ? 'overflow-hidden'
          : showPadding
            ? 'overflow-auto p-[32px_16px_16px_32px]'
            : 'overflow-auto'
      "
      class="h-full min-h-0 bg-layout"
    />
  </RouterView>
</template>

<style></style>
