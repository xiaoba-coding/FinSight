import { request } from '../request';

/** 获取用户列表（管理员，分页 + 组织标签过滤） */
export function fetchUserList(params: Api.User.SearchParams) {
  return request<Api.User.List>({ url: '/admin/users/list', params });
}

/** 获取当前用户组织标签信息 */
export function fetchUserOrgTags() {
  return request<Api.OrgTag.Mine>({ url: '/users/org-tags' });
}

/** 设置用户主组织标签 */
export function fetchSetPrimaryOrg(primaryOrg: string) {
  return request({ url: '/users/primary-org', method: 'PUT', data: { primaryOrg } });
}

/** 管理员为用户分配组织标签 */
export function fetchAssignOrgTags(userId: number | string, orgTags: string[]) {
  return request({
    url: `/admin/users/${userId}/org-tags`,
    method: 'PUT',
    data: { orgTags }
  });
}
