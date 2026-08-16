import type { Ref } from 'vue';

/**
 * 解析 WebSocket 聊天流事件并挂载到消息列表
 *
 * 定序（主控裁决 #6）：start(assistant push 后) → status → chunk/citation/calc → completion{finished} / error。
 * 守卫：start 帧乱序/缺失时按 msgId 定位失败则放弃，防错挂/空数组报错。
 *
 * @param list   消息列表（chat store 的 list）
 * @param wsData WS 原始消息帧（chat store 的 wsData，字符串 JSON）
 */
export function useChatStream(list: Ref<Api.Chat.Message[]>, wsData: Ref<string>) {
  watch(wsData, val => {
    let data: Record<string, any>;
    try {
      data = JSON.parse(val);
    } catch {
      return; // 非 JSON 帧（理论不出现），静默丢弃
    }

    // start 帧：记录 msgId（定序保证 start 在 assistant 消息 push 之后，此处仍加守卫防异常）
    if (data.type === 'start' && data.msgId) {
      const assistant = list.value[list.value.length - 1];
      if (assistant?.role === 'assistant') assistant.msgId = data.msgId;
      return;
    }

    // 按 msgId 定位消息；找不到或末尾非 assistant 则放弃，防错挂/空数组报错
    const target = data.msgId
      ? list.value.find(m => m.msgId === data.msgId)
      : list.value.length && list.value[list.value.length - 1].role === 'assistant'
        ? list.value[list.value.length - 1]
        : undefined;
    if (!target) return;

    // 结构化事件挂载：citation 帧挂引用溯源角标，calc 帧挂计算过程面板数据
    if (data.type === 'citation') target.citations = data.citations;
    if (data.type === 'calc') {
      target.calcSteps = data.steps;
      target.calcResult = data.result;
      target.calcUnit = data.unit;
    }

    if (data.type === 'completion' && data.status === 'finished' && target.status !== 'error') {
      target.status = 'finished';
    }
    if (data.error) target.status = 'error';
    else if (data.chunk) {
      target.status = 'loading';
      target.content += data.chunk;
    }
  });
}
