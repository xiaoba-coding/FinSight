import { request } from '../request';

/** 获取当前用户对话历史（Redis 会话，按时间过滤） */
export function fetchConversation(params: { start_date: string; end_date: string }) {
  return request<Api.Chat.Message[]>({
    url: '/users/conversation',
    params
  });
}

/** 管理员查询指定用户的对话历史 */
export function fetchAdminConversation(params: { userid: number; start_date: string; end_date: string }) {
  return request<Api.Chat.Message[]>({
    url: '/admin/conversation',
    params
  });
}

/** 获取 WebSocket 停止指令令牌（停止 AI 流式响应） */
export function fetchWebSocketToken() {
  return request<Api.Chat.Token>({ url: '/chat/websocket-token' });
}

/** 会话列表（含标题/时间与当前会话 ID） */
export function fetchConversationList() {
  return request<Api.Chat.ConversationList>({ url: '/users/conversation/list' });
}

/** 新建会话（后端生成 id 并设为当前） */
export function fetchCreateConversation() {
  return request<{ conversationId: string }>({ url: '/users/conversation', method: 'POST' });
}

/** 切换当前会话 */
export function fetchSwitchConversation(conversationId: string) {
  return request({ url: `/users/conversation/current/${conversationId}`, method: 'PUT' });
}

/** 删除会话（若为当前会话则重置，下次自动新建） */
export function fetchDeleteConversation(conversationId: string) {
  return request({ url: `/users/conversation/${conversationId}`, method: 'DELETE' });
}
