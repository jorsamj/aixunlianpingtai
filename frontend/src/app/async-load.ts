import {reactive} from 'vue';
import {
  PAGE_BUILD_IDENTITY, formatBuildIdentity, sameBuildIdentity,
  type FrontendBuildIdentity,
} from './build-identity';

export const ASYNC_LOAD_MAX_ATTEMPTS = 3;
export type AsyncFailureKind = 'component' | 'route' | 'preload';

export interface AsyncLoadFailure {
  id: string;
  kind: AsyncFailureKind;
  label: string;
  message: string;
  detail: string;
  resource: string;
  pageIdentity: FrontendBuildIdentity;
  currentIdentity: FrontendBuildIdentity | null;
  identityChanged: boolean;
  missingFromCurrentBuild: boolean;
  retryable: boolean;
  retryExhausted: boolean;
  attempts: number;
}

interface AsyncLoadState {
  localFailures: Record<string, true>;
  globalFailure: AsyncLoadFailure | null;
}

export const asyncLoadState = reactive<AsyncLoadState>({localFailures: {}, globalFailure: null});
let viewSerial = 0;
let globalRequest = 0;

export function createAsyncViewId() {
  return `async-view-${++viewSerial}`;
}

export function markLocalFailure(id: string) {
  asyncLoadState.localFailures[id] = true;
}

export function clearLocalFailure(id: string) {
  delete asyncLoadState.localFailures[id];
}

export function reloadFrontendPage() {
  if (typeof window !== 'undefined') window.location.reload();
}

export function isAsyncModuleError(error: unknown) {
  const message = error instanceof Error ? `${error.name}: ${error.message}`
    : typeof error === 'string' ? error : String((error as {message?: unknown})?.message || error || '');
  return /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Failed to load module script|Unable to preload|dynamically imported module|Loading chunk [\w-]+ failed|module script load failed/i.test(message);
}

function errorMessage(error: unknown) {
  if (error instanceof Error) return error.message || error.name;
  if (typeof error === 'string') return error;
  try { return JSON.stringify(error); } catch { return String(error ?? ''); }
}

export function extractFailedResource(message: string) {
  const match = message.match(/(?:https?:\/\/[^\s)'"<>]+)?\/app\/[^\s)'"<>]+\.(?:js|css)(?:\?[^\s)'"<>]*)?/i);
  if (match) return match[0];
  const relative = message.match(/\/?assets\/[^\s)'"<>]+\.(?:js|css)(?:\?[^\s)'"<>]*)?/i);
  return relative ? relative[0].startsWith('/') ? `/app${relative[0]}` : `/app/${relative[0]}` : '';
}

function resourceKey(resource: string) {
  if (!resource) return '';
  try {
    const url = new URL(resource, typeof location !== 'undefined' ? location.origin : 'http://localhost');
    const path = url.pathname;
    if (path.startsWith('/app/')) return path.slice('/app/'.length);
    return path.replace(/^\/+/, '');
  } catch {
    return resource.replace(/^\/app\//, '').replace(/^\//, '').split(/[?#]/)[0];
  }
}

async function currentBuildReceipt(): Promise<{identity: FrontendBuildIdentity; assets: Record<string, unknown>} | null> {
  if (typeof fetch !== 'function') return null;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4000);
  try {
    const response = await fetch('/app/offline-assets.json', {
      cache: 'no-store', credentials: 'same-origin', headers: {Accept: 'application/json'}, signal: controller.signal,
    });
    if (!response.ok) return null;
    const text = await response.text();
    const raw = JSON.parse(text) as Record<string, unknown>;
    if (!raw || typeof raw.checkout_sha !== 'string' || !raw.checkout_sha
        || !raw.assets || typeof raw.assets !== 'object' || Array.isArray(raw.assets)) return null;
    return {
      identity: {
        sha: typeof raw.sha === 'string' ? raw.sha : null,
        checkout_sha: raw.checkout_sha,
        build_origin: typeof raw.build_origin === 'string' ? raw.build_origin : 'unknown',
      },
      assets: raw.assets as Record<string, unknown>,
    };
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function sanitizeDetail(value: string) {
  return value.replace(/[\r\n\t]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 300);
}

export async function describeAsyncLoadFailure(error: unknown, options: {
  kind: AsyncFailureKind;
  label: string;
  id?: string;
}): Promise<AsyncLoadFailure> {
  const detail = sanitizeDetail(errorMessage(error));
  const resource = extractFailedResource(detail);
  const resourcePath = resourceKey(resource);
  const moduleFailure = isAsyncModuleError(error);
  const receipt = await currentBuildReceipt();
  const currentIdentity = receipt?.identity || null;
  const identityChanged = Boolean(receipt && !sameBuildIdentity(PAGE_BUILD_IDENTITY, receipt.identity));
  const missingFromCurrentBuild = Boolean(receipt && resourcePath
    && !Object.prototype.hasOwnProperty.call(receipt.assets, resourcePath));
  let message: string;
  if (!moduleFailure) {
    message = '组件加载失败：所需前端组件未能初始化。请重试或刷新页面。';
  } else if (identityChanged && receipt) {
    message = `前端资源加载失败：检测到前端构建身份变化（当前页面：${formatBuildIdentity(PAGE_BUILD_IDENTITY)}；当前服务前端：${formatBuildIdentity(receipt.identity)}）。请刷新页面加载当前构建。`;
  } else if (missingFromCurrentBuild && resourcePath) {
    message = `前端资源加载失败：当前前端构建清单未包含 ${resourcePath}。请刷新页面；若仍失败请核对发布产物完整性。`;
  } else if (resourcePath) {
    message = `前端资源加载失败：无法读取 ${resourcePath}。可能为网络中断、资源暂不可用或发布/缓存不一致，请重试或刷新页面。`;
  } else {
    message = '前端资源加载失败：无法读取所需前端资源。可能为网络中断、资源暂不可用或发布/缓存不一致，请重试或刷新页面。';
  }
  if (identityChanged && resourcePath && !message.includes(resourcePath)) message += `（资源 ${resourcePath}）`;
  return {
    id: options.id || `async-${options.kind}-${options.label}`,
    kind: options.kind,
    label: options.label,
    message,
    detail,
    resource: resourcePath,
    pageIdentity: PAGE_BUILD_IDENTITY,
    currentIdentity,
    identityChanged,
    missingFromCurrentBuild,
    retryable: true,
    retryExhausted: false,
    attempts: 1,
  };
}

export async function reportGlobalAsyncFailure(error: unknown, label = '页面资源') {
  const token = ++globalRequest;
  const info = await describeAsyncLoadFailure(error, {kind: 'preload', label, id: 'global-preload'});
  if (token !== globalRequest) return;
  asyncLoadState.globalFailure = {...info, retryable: false, retryExhausted: false};
}

export function clearGlobalAsyncFailure() {
  globalRequest += 1;
  asyncLoadState.globalFailure = null;
}

let guardsInstalled = false;
export function installAsyncLoadGuards() {
  if (guardsInstalled || typeof window === 'undefined') return;
  guardsInstalled = true;
  window.addEventListener('vite:preloadError', event => {
    const payload = (event as Event & {payload?: unknown}).payload;
    void reportGlobalAsyncFailure(payload ?? new Error('Unable to preload frontend resource'), '页面资源');
  });
  window.addEventListener('unhandledrejection', event => {
    if (isAsyncModuleError(event.reason)) void reportGlobalAsyncFailure(event.reason, '页面资源');
  });
}
