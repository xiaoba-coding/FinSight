<script setup lang="ts">
import AppSidebar from '../modules/app-sidebar/index.vue';
import GlobalContent from '../modules/global-content/index.vue';

defineOptions({
  name: 'AppLayout'
});
</script>

<template>
  <div class="flex h-full min-h-0 bg-layout">
    <aside class="h-full w-260px shrink-0 border-r border-[#e8e8e8] dark:border-[#2a2a2a]">
      <AppSidebar />
    </aside>

    <main class="min-h-0 min-w-0 flex-1 overflow-hidden">
      <GlobalContent />
    </main>
  </div>
</template>

<style scoped></style>
