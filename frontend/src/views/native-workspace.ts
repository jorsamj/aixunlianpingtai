type QueryValue = string | undefined;

// Shared handoff URL builder for Embedded read-only pages. The target is the
// one formal SPA owner; page params only describe the Legacy return page.
export function nativeWorkspaceHref(
  projectId: string,
  path: string,
  legacyPage: string,
  options: {query?: Record<string, QueryValue>; returnQuery?: Record<string, QueryValue>} = {},
) {
  const base = new URL(window.location.href);
  base.hash = '';
  base.searchParams.set('spa_handoff', '1');
  base.searchParams.set('project_id', projectId);
  base.searchParams.set('page', legacyPage);
  for (const [key, value] of Object.entries(options.returnQuery || {}))
    if (value) base.searchParams.set(key, value);
  const targetQuery = new URLSearchParams();
  for (const [key, value] of Object.entries(options.query || {}))
    if (value) targetQuery.set(key, value);
  targetQuery.set('returnTo', base.pathname + base.search);
  return `${base.origin}/app/#/projects/${encodeURIComponent(projectId)}/${path}?${targetQuery}`;
}
