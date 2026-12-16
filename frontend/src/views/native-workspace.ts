type QueryValue = string | string[] | undefined;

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
    if (Array.isArray(value)) value.forEach(item => base.searchParams.append(key,item));
    else if (value) base.searchParams.set(key, value);
  const targetQuery = new URLSearchParams();
  for (const [key, value] of Object.entries(options.query || {}))
    if (Array.isArray(value)) value.forEach(item => targetQuery.append(key,item));
    else if (value) targetQuery.set(key, value);
  targetQuery.set('returnTo', base.pathname + base.search);
  return `${base.origin}/app/#/projects/${encodeURIComponent(projectId)}/${path}?${targetQuery}`;
}

// Accept only a same-origin Legacy business path for "返回来源". A leading
// slash alone is not enough: protocol-relative URLs, backslashes, control
// characters, credentials, API/static paths and the /app/ shell itself are
// rejected instead of being navigated to with a lost or foreign context.
const BUSINESS_RETURN_MAX_LENGTH = 4000;
export function safeReturnHref(
  value: unknown, origin: string = window.location.origin,
): string {
  if (typeof value !== 'string' || !value || value.length > BUSINESS_RETURN_MAX_LENGTH)
    return '';
  if (value !== value.trim() || !value.startsWith('/') || value.startsWith('//')
      || value.startsWith('/\\') || /[\\\u0000-\u001f\u007f]/.test(value))
    return '';
  let parsed: URL;
  try {
    parsed = new URL(value, origin);
  } catch {
    return '';
  }
  if (parsed.origin !== origin || (parsed.protocol !== 'http:' && parsed.protocol !== 'https:'))
    return '';
  if (parsed.username || parsed.password || !parsed.pathname.startsWith('/'))
    return '';
  if (parsed.pathname === '/app' || parsed.pathname.startsWith('/app/')
      || parsed.pathname === '/api' || parsed.pathname.startsWith('/api/')
      || parsed.pathname.startsWith('/static/'))
    return '';
  return parsed.pathname + parsed.search + parsed.hash;
}
