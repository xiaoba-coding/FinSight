import { fakePaginationRequest, request } from '../request';

/** 获取组织标签树（管理员） */
export function fetchGetOrgTagList() {
  return fakePaginationRequest<Api.OrgTag.List>({ url: '/admin/org-tags/tree' });
}

/** 创建组织标签（管理员） */
export function fetchCreateOrgTag(data: { tagId: string; name: string; description: string; parentTag: string | null }) {
  return request({
    url: '/admin/org-tags',
    method: 'POST',
    data
  });
}

/** 更新组织标签（管理员） */
export function fetchUpdateOrgTag(tagId: string, data: { name: string; description: string; parentTag: string | null }) {
  return request({
    url: `/admin/org-tags/${tagId}`,
    method: 'PUT',
    data
  });
}

/** 删除组织标签（管理员） */
export function fetchDeleteOrgTag(tagId: string) {
  return request({
    url: `/admin/org-tags/${tagId}`,
    method: 'DELETE'
  });
}
