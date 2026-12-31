export interface FrontendBuildIdentity {
  sha: string | null;
  checkout_sha: string;
  build_origin: string;
}

declare const __VUE_APP_BUILD_IDENTITY__: string | undefined;

function parseIdentity(): FrontendBuildIdentity {
  try {
    const raw = typeof __VUE_APP_BUILD_IDENTITY__ === 'string'
      ? JSON.parse(__VUE_APP_BUILD_IDENTITY__) as Record<string, unknown>
      : null;
    if (!raw || typeof raw.checkout_sha !== 'string' || !raw.checkout_sha) {
      return {sha: null, checkout_sha: '', build_origin: 'unknown'};
    }
    return {
      sha: typeof raw.sha === 'string' ? raw.sha : null,
      checkout_sha: raw.checkout_sha,
      build_origin: typeof raw.build_origin === 'string' ? raw.build_origin : 'unknown',
    };
  } catch {
    return {sha: null, checkout_sha: '', build_origin: 'unknown'};
  }
}

export const PAGE_BUILD_IDENTITY: FrontendBuildIdentity = parseIdentity();

export function sameBuildIdentity(left: FrontendBuildIdentity | null | undefined, right: FrontendBuildIdentity | null | undefined) {
  if (!left || !right) return false;
  return (left.sha || '') === (right.sha || '')
    && (left.checkout_sha || '') === (right.checkout_sha || '')
    && (left.build_origin || '') === (right.build_origin || '');
}

export function formatBuildIdentity(identity: FrontendBuildIdentity | null | undefined) {
  if (!identity) return '未提供';
  const source = identity.build_origin === 'github-actions' ? 'CI 构建'
    : identity.build_origin === 'local-check' ? '本地检查构建'
      : identity.build_origin || '未知来源';
  const checkout = identity.checkout_sha || '未知提交';
  const artifact = identity.sha && identity.sha !== identity.checkout_sha ? ` · 制品 ${identity.sha}` : '';
  return `${source} · ${checkout}${artifact}`;
}
