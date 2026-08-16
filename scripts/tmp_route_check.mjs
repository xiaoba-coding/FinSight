// 临时脚本：模拟 app-layout.ts 的 createPersistentAppRoutes + transform 后的单页路由结构，
// 用真实 vue-router 验证 /chat /knowledge /profile 是否可匹配。
import { createRouter, createMemoryHistory } from 'vue-router';

// 模拟 transformElegantRoutesToVueRoutes 对单页路由的输出（与 transform.ts 一致）
const BaseLayout = { name: 'BaseLayout' };
const BlankLayout = { name: 'BlankLayout' };

function singleLevel(name, path, view) {
  return {
    path,
    component: BaseLayout,
    meta: { title: name },
    children: [{ name, path: '', component: view, meta: { title: name } }]
  };
}

const transformedRoutes = [
  { path: '/403', component: BlankLayout, meta: { title: '403' }, children: [{ name: '403', path: '', component: {} }] },
  { path: '/404', component: BlankLayout, meta: { title: '404' }, children: [{ name: '404', path: '', component: {} }] },
  { path: '/500', component: BlankLayout, meta: { title: '500' }, children: [{ name: '500', path: '', component: {} }] },
  singleLevel('chat', '/chat', { name: 'ChatView' }),
  singleLevel('chat-history', '/chat-history', { name: 'ChatHistoryView' }),
  singleLevel('iframe-page', '/iframe-page/:url', { name: 'IframePageView' }),
  singleLevel('knowledge-base', '/knowledge-base', { name: 'KnowledgeBaseView' }),
  { path: '/login/:module?', component: BlankLayout, meta: { title: 'login' }, children: [{ name: 'login', path: '', component: {} }] },
  singleLevel('org-tag', '/org-tag', { name: 'OrgTagView' }),
  singleLevel('personal-center', '/personal-center', { name: 'PersonalCenterView' }),
  singleLevel('user', '/user', { name: 'UserView' })
];

// 复制 app-layout.ts 的 createPersistentAppRoutes 逻辑
const appRoutePathMap = {
  'knowledge-base': '/knowledge',
  'personal-center': '/profile'
};

function createPersistentAppRoutes(routes, appLayout) {
  const appLayoutRoutes = routes.filter(route => route.component === appLayout && route.children?.length === 1);
  if (!appLayoutRoutes.length) return routes;
  const appLayoutRouteSet = new Set(appLayoutRoutes);
  const appLayoutChildren = appLayoutRoutes.map(route => {
    const child = route.children[0];
    const path = appRoutePathMap[String(child.name)] ?? route.path;
    return { ...child, path };
  });
  return [
    { path: '/', component: appLayout, meta: { title: 'app-layout' }, children: appLayoutChildren },
    ...routes.filter(route => !appLayoutRouteSet.has(route))
  ];
}

const vueRoutes = createPersistentAppRoutes(transformedRoutes, BaseLayout);

console.log('=== 合并后路由结构 ===');
console.log(JSON.stringify(vueRoutes, (k, v) => (k === 'component' ? v.name : v), 2));

const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { name: 'root', path: '/', redirect: '/chat', meta: { title: 'root', constant: true } },
    { name: 'not-found', path: '/:pathMatch(.*)*', component: { name: 'NotFound' }, meta: { title: 'not-found', constant: true } },
    ...vueRoutes
  ]
});

// 模拟守卫 getIsAuthRouteExist 依赖的 routeMap（transform.ts）
const routeMap = {
  root: '/', 'not-found': '/:pathMatch(.*)*', 403: '/403', 404: '/404', 500: '/500',
  chat: '/chat', 'chat-history': '/chat-history', 'iframe-page': '/iframe-page/:url',
  'knowledge-base': '/knowledge-base', login: '/login/:module(pwd-login|code-login|register|reset-pwd|bind-wechat)?',
  'org-tag': '/org-tag', 'personal-center': '/personal-center', user: '/user'
};

console.log('\n=== 路径匹配验证 ===');
for (const p of ['/', '/chat', '/knowledge', '/profile', '/knowledge-base', '/personal-center', '/chat-history', '/user']) {
  const resolved = router.resolve(p);
  const name = resolved.name || '(无 name，可能 not-found)';
  console.log(`${p.padEnd(20)} -> name=${String(name).padEnd(16)} matched=${resolved.matched.map(m => m.name || '/').join(' > ')}`);
  // 模拟守卫 getIsAuthRouteExist：getRouteName 查 routeMap
  const routeName = Object.entries(routeMap).find(([, v]) => v === p)?.[0] || null;
  console.log(`  [守卫] getRouteName('${p}') = ${routeName}`);
}
