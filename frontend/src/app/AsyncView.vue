<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref,shallowRef,type Component} from 'vue';
import AsyncLoadFeedback from '../components/AsyncLoadFeedback.vue';
import {
  ASYNC_LOAD_MAX_ATTEMPTS,clearGlobalAsyncFailure,clearLocalFailure,createAsyncViewId,describeAsyncLoadFailure,
  markLocalFailure,reloadFrontendPage,
} from './async-load';
import type {AsyncFailureKind,AsyncLoadFailure} from './async-load';

defineOptions({inheritAttrs:false});
const props = withDefaults(defineProps<{
  loader: () => Promise<{default?: Component} | Component>;
  label: string;
  kind?: AsyncFailureKind;
  maxAttempts?: number;
}>(), {kind: 'component', maxAttempts: ASYNC_LOAD_MAX_ATTEMPTS});
const loaded = shallowRef<Component | null>(null);
const loading = ref(true);
const retrying = ref(false);
const failure = ref<AsyncLoadFailure | null>(null);
const failureId = createAsyncViewId();
let generation = 0;
let attempts = 0;

async function begin(initial: boolean) {
  if (!initial && (retrying.value || attempts >= props.maxAttempts || failure.value?.retryable === false)) return;
  const ticket = ++generation;
  if (initial) {
    attempts = 1;
    loaded.value = null;
  } else {
    attempts += 1;
    retrying.value = true;
  }
  failure.value = null;
  loading.value = true;
  clearLocalFailure(failureId);
  try {
    const module = await props.loader();
    if (ticket !== generation) return;
    const component = (module && typeof module === 'object' && 'default' in module)
      ? (module as {default?: Component}).default
      : module as Component | undefined;
    if (!component) throw new Error('前端资源未导出可用组件');
    loaded.value = component;
    loading.value = false;
  } catch (error) {
    if (ticket !== generation) return;
    const info = await describeAsyncLoadFailure(error, {kind: props.kind, label: props.label, id: failureId});
    if (ticket !== generation) return;
    failure.value = {
      ...info,
      attempts,
      retryable: attempts < props.maxAttempts,
      retryExhausted: attempts >= props.maxAttempts,
    };
    loading.value = false;
    markLocalFailure(failureId);
    clearGlobalAsyncFailure();
  } finally {
    if (ticket === generation) retrying.value = false;
  }
}

onMounted(() => void begin(true));
onBeforeUnmount(() => {
  generation += 1;
  clearLocalFailure(failureId);
});
</script>

<template>
  <AsyncLoadFeedback v-if="loading" phase="loading" :label="props.label" />
  <AsyncLoadFeedback v-else-if="failure" phase="error" :label="props.label" :failure="failure" :retrying="retrying"
    @retry="begin(false)" @refresh="reloadFrontendPage" />
  <component v-else :is="loaded" v-bind="$attrs" />
</template>
