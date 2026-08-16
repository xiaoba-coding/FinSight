<script setup lang="ts">
import AnalysisContextBar from './modules/analysis-context-bar.vue';
import ChatList from './modules/chat-list.vue';
import InputBox from './modules/input-box.vue';
</script>

<template>
  <!-- ChatGPT 风格：会话栏已并入全局 Sidebar，此处仅消息区 -->
  <div class="h-full flex flex-col bg-white dark:bg-[#212121]">
    <AnalysisContextBar />
    <ChatList />
    <InputBox />
  </div>
</template>

<style scoped></style>
