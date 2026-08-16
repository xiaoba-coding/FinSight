import { useWebSocket } from '@vueuse/core';
import {
  fetchConversationList,
  fetchCreateConversation,
  fetchDeleteConversation,
  fetchSwitchConversation
} from '@/service/api';

export const useChatStore = defineStore(SetupStoreId.Chat, () => {
  type AnalysisMode = 'single' | 'compare';
  type AnalysisReport = Pick<
    Api.KnowledgeBase.UploadTask,
    'fileName' | 'fileMd5' | 'createdAt' | 'parseStatus' | 'chunkCount' | 'tableChunks' | 'totalPages'
  >;

  const conversationId = ref<string>('');
  const input = ref<Api.Chat.Input>({ message: '' });
  const analysisReports = ref<AnalysisReport[]>([]);
  const analysisMode = ref<AnalysisMode>('compare');

  const list = ref<Api.Chat.Message[]>([]);

  // 会话管理
  const conversations = ref<Api.Chat.ConversationItem[]>([]);
  const currentConversationId = ref<string>('');
  const creatingConversation = ref(false);

  /** 列表中不存在空会话，且当前会话已产生消息后，才允许继续新建会话。 */
  const canCreateConversation = computed(() => {
    // 新建后即使切换到旧会话，也不能绕过限制继续创建，避免累积多个空会话。
    if (conversations.value.some(conversation => !conversation.createdAt)) return false;
    if (!currentConversationId.value) return true;

    const currentConversation = conversations.value.find(
      conversation => conversation.conversationId === currentConversationId.value
    );

    return list.value.length > 0 || Boolean(currentConversation?.createdAt);
  });

  const store = useAuthStore();

  // WS URL 随 token 变化（computed），token 刷新/重新登录后自动重连
  const wsUrl = computed(() => `/proxy-ws/chat/${store.token}`);

  const {
    status: wsStatus,
    data: wsData,
    send: wsSend,
    open: wsOpen,
    close: wsClose
  } = useWebSocket(wsUrl, {
    autoReconnect: true,
    immediate: true
  });

  const scrollToBottom = ref<null | (() => void)>(null);

  /** 最近会话统一按首条消息时间倒序；尚未发送消息的新会话固定置顶。 */
  function sortConversationsByRecency(items: Api.Chat.ConversationItem[]) {
    return items
      .map((item, index) => ({ item, index }))
      .sort((left, right) => {
        if (!left.item.createdAt && right.item.createdAt) return -1;
        if (left.item.createdAt && !right.item.createdAt) return 1;

        const leftTime = left.item.createdAt ? Date.parse(left.item.createdAt) : 0;
        const rightTime = right.item.createdAt ? Date.parse(right.item.createdAt) : 0;
        const timeDifference = rightTime - leftTime;

        // 同一时间保持接口原顺序，避免列表在刷新时发生无意义跳动。
        return timeDifference || left.index - right.index;
      })
      .map(({ item }) => item);
  }

  function setAnalysisReports(reports: AnalysisReport[]) {
    analysisReports.value = reports.slice(0, 2);
    if (analysisReports.value.length < 2) analysisMode.value = 'single';
  }

  function setAnalysisMode(mode: AnalysisMode) {
    analysisMode.value = mode === 'compare' && analysisReports.value.length < 2 ? 'single' : mode;
  }

  /** 将文档范围作为检索约束附加在用户问题之后：保留问题开头，避免污染会话标题。 历史消息展示时由 ChatMessage 移除该内部范围块。 */
  function buildScopedMessage(message: string) {
    if (!analysisReports.value.length) return message;

    const files = analysisReports.value.map(report => `- ${report.fileName}`).join('\n');
    // 避免内部标签使用“对比”等计算触发词；是否进入计算链路应只由用户问题决定。
    const mode = analysisMode.value === 'compare' ? '跨报告分析' : '单份财报解读';

    return `${message}\n\n[FINSIGHT_SCOPE_START]\n分析模式：${mode}\n强制证据范围：仅允许使用以下财报，忽略其他文档的检索结果；若证据不足请明确说明。\n${files}\n[FINSIGHT_SCOPE_END]`;
  }

  /** 加载会话列表（含当前会话 ID） */
  async function loadConversations() {
    const { error, data } = await fetchConversationList();
    if (error) return;
    conversations.value = sortConversationsByRecency(data.list ?? []);
    currentConversationId.value = data.current ?? '';
    // 同步后端当前会话到本地 conversationId（WS 消息归属）
    if (data.current) conversationId.value = data.current;
  }

  /** 新建会话并切换（后端设为当前，WS 后续消息自动进入新会话） */
  async function createConversation() {
    if (!canCreateConversation.value || creatingConversation.value) return false;

    creatingConversation.value = true;
    try {
      const { error, data } = await fetchCreateConversation();
      if (error) return false;
      currentConversationId.value = data.conversationId;
      conversationId.value = data.conversationId;
      conversations.value.unshift({ conversationId: data.conversationId, title: '新会话' });
      list.value = [];
      return true;
    } finally {
      creatingConversation.value = false;
    }
  }

  /** 切换会话：更新后端当前会话 + 本地状态（历史由 chat-list 按当前会话重新拉取） */
  async function switchConversation(id: string) {
    if (id === currentConversationId.value) return;
    const { error } = await fetchSwitchConversation(id);
    if (error) return;
    currentConversationId.value = id;
    conversationId.value = id;
  }

  /** 删除会话（当前会话被删时后端重置，本地回退到剩余列表首个或清空） */
  async function deleteConversation(id: string) {
    const { error } = await fetchDeleteConversation(id);
    if (error) return;
    conversations.value = conversations.value.filter(c => c.conversationId !== id);
    if (currentConversationId.value === id) {
      currentConversationId.value = '';
      conversationId.value = '';
      list.value = [];
    }
  }

  return {
    input,
    analysisReports,
    analysisMode,
    conversationId,
    list,
    conversations,
    currentConversationId,
    canCreateConversation,
    creatingConversation,
    wsUrl,
    wsStatus,
    wsData,
    wsSend,
    wsOpen,
    wsClose,
    scrollToBottom,
    setAnalysisReports,
    setAnalysisMode,
    buildScopedMessage,
    loadConversations,
    createConversation,
    switchConversation,
    deleteConversation
  };
});
