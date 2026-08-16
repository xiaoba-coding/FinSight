import { request } from '../request';

/** 按文件名获取下载链接（token 走 URL 参数，兼容旧路径） */
export function fetchDownloadUrl(fileName: string, token: string) {
  return request<Api.Document.DownloadResponse>({
    url: '/documents/download',
    params: { fileName, token }
  });
}

/**
 * 获取原文预览（主控裁决 #9 双路径）
 *
 * 新路径：fileMd5 + pageNo（引用溯源角标点击，window.open(previewUrl#page=N) 定位物理页）；
 * 旧路径：fileName + token（兼容 file-preview.vue）。
 */
export function fetchPreview(params: {
  fileMd5?: string;
  pageNo?: number;
  blockType?: 'paragraph' | 'table';
  fileName?: string;
  token?: string;
}) {
  return request<Api.Document.PreviewResponse>({
    url: '/documents/preview',
    params
  });
}
