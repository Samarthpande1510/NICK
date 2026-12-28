import { defineRouteMiddleware } from '@astrojs/starlight/route-data';

export const onRequest = defineRouteMiddleware((context) => {
  const { head, entry } = context.locals.starlightRoute;
  const tab = head.find((item) => item.tag === 'title');
  if (tab?.content?.endsWith(' | NICK')) tab.content = entry.data.title;
});
