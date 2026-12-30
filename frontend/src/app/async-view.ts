import {defineComponent,h,type Component} from 'vue';
import AsyncView from './AsyncView.vue';

export interface AsyncViewOptions {
  kind?: 'component' | 'route';
  maxAttempts?: number;
}

export function createAsyncView(loader: () => Promise<{default?: Component} | Component>, label: string, options: AsyncViewOptions = {}) {
  return defineComponent({
    name: `AsyncViewBoundary`,
    inheritAttrs: false,
    setup(_, {attrs}) {
      return () => h(AsyncView, {...attrs, loader, label, kind: options.kind || 'component', maxAttempts: options.maxAttempts});
    },
  });
}

export function asyncRoute(loader: () => Promise<{default?: Component} | Component>, label: string) {
  return createAsyncView(loader, label, {kind: 'route'});
}
