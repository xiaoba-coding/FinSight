import type { RouteComponent, RouteRecordRaw } from 'vue-router';

const appRoutePathMap: Record<string, string> = {
  'knowledge-base': '/knowledge',
  'personal-center': '/profile'
};

/**
 * Collapse generated single-page base routes under one persistent application layout.
 * Elegant Router generates one layout wrapper per page by default, which would remount
 * the sidebar whenever users move between top-level pages.
 */
export function createPersistentAppRoutes(
  transformedRoutes: RouteRecordRaw[],
  appLayout: RouteComponent | (() => Promise<RouteComponent>)
) {
  const appLayoutRoutes = transformedRoutes.filter(
    route => route.component === appLayout && route.children?.length === 1
  );

  if (!appLayoutRoutes.length) return transformedRoutes;

  const appLayoutRouteSet = new Set(appLayoutRoutes);
  const appLayoutChildren = appLayoutRoutes.map(route => {
    const child = route.children![0];
    const path = appRoutePathMap[String(child.name)] ?? route.path;

    return {
      ...child,
      path
    } as RouteRecordRaw;
  });

  return [
    {
      path: '/',
      component: appLayout,
      meta: { title: 'app-layout' },
      children: appLayoutChildren
    } as RouteRecordRaw,
    ...transformedRoutes.filter(route => !appLayoutRouteSet.has(route))
  ];
}
