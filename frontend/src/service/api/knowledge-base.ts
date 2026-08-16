import { REQUEST_ID_KEY } from '~/packages/axios/src';
import { fakePaginationRequest, request } from '../request';

/** 获取上传文件列表（后端返回未分页数组，前端套用表格分页结构展示） */
export function fetchUploadList() {
  return fakePaginationRequest<Api.KnowledgeBase.List>({ url: '/documents/uploads' });
}

/** 删除文档（含 ES/MinIO/MySQL 全链路清理） */
export function fetchDeleteDocument(fileMd5: string) {
  return request({ url: `/documents/${fileMd5}`, method: 'DELETE' });
}

/** 获取文件上传状态（断点续传查询已上传分片） */
export function fetchUploadStatus(fileMd5: string) {
  return request<Api.KnowledgeBase.Progress>({
    url: '/upload/status',
    params: { file_md5: fileMd5 }
  });
}

/**
 * 分片上传（10 分钟超时，携带请求 ID 支持取消）
 *
 * 必须构造真正的 FormData：axios 只对 FormData/Blob 等类型保持 multipart 序列化，
 * 普通对象 + 手动 Content-Type: multipart/form-data 不会转 FormData，
 * 会导致请求体非法（对象被序列化为 "[object Object]" 或浏览器层报错），后端收不到合法分片。
 * Content-Type 交给 axios 自动设置（含 boundary），不要手动指定。
 */
export function fetchUploadChunk(options: {
  data: Record<string, unknown>;
  requestId: string;
}) {
  const { data, requestId } = options;
  const formData = new FormData();
  Object.entries(data).forEach(([key, value]) => {
    // 跳过 null/undefined/''，避免 orgTag 等空值被转成字符串 "null" 传给后端
    if (value == null || value === '') return;
    formData.append(key, value as Blob | string);
  });

  return request<Api.KnowledgeBase.Progress>({
    url: '/upload/chunk',
    method: 'POST',
    data: formData,
    headers: {
      [REQUEST_ID_KEY]: requestId
    },
    timeout: 10 * 60 * 1000
  });
}

/** 合并文件分片并触发 Kafka 异步处理链路 */
export function fetchMergeFile(data: Api.KnowledgeBase.Merge) {
  return request({
    url: '/upload/merge',
    method: 'POST',
    data
  });
}
