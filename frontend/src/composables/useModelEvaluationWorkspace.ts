/** State and business ordering for the independent evaluation workspace. */
import {computed, reactive, ref, watch} from 'vue';
import {browseError} from '../api/model-browse';
import {
  createEvaluation, listEvaluations, previewEligibility,
  type EvaluationEligibility, type EvaluationRun,
} from '../api/model-evaluation';
import {request} from '../app/http';
import {useReadScope} from './useReadScope';

type VersionRow = {id: string; version_name?: string; framework?: string; training_status?: string;
  model_sha256?: string};

const UUID4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function useModelEvaluationWorkspace(scope: {projectId: string; algorithmId: string},
                                            context: {signal: AbortSignal}) {
  const reads = useReadScope(context);
  const versions = ref<VersionRow[]>([]);
  const selected = ref<string[]>([]);
  const eligibility = ref<EvaluationEligibility>();
  const history = ref<EvaluationRun[]>([]);
  const historyTotal = ref(0);
  const submitError = ref('');
  const submitted = ref<{batchId: string; imageCount: number; evaluations: number}>();
  const form = reactive({
    name: '', description: '', selectionRef: '', protocol: 'blind_detection_v1',
    operatingConf: 0.25, iouThresholds: '0.5,0.75',
  });

  const requestId = ref('');
  function newRequestId(): string {
    const cryptoApi = globalThis.crypto;
    if (cryptoApi && typeof cryptoApi.randomUUID === 'function') return cryptoApi.randomUUID();
    // Deterministic fallback is never used for submission: the user must retry.
    return '';
  }

  const thresholds = computed(() => form.iouThresholds
    .split(',').map(value => Number(value.trim())).filter(value => Number.isFinite(value) && value > 0 && value <= 1));

  const canPreview = computed(() =>
    selected.value.length > 0 && /^trainselection_[0-9a-f]{32}$/.test(form.selectionRef.trim()));

  const canSubmit = computed(() =>
    canPreview.value && form.name.trim().length > 0 && Boolean(eligibility.value?.final_image_count));

  const counts = computed(() => eligibility.value?.counts);

  function loadVersions() {
    const url = '/api/v12/projects/' + encodeURIComponent(scope.projectId) + '/algorithms/' +
      encodeURIComponent(scope.algorithmId);
    return reads.run('versions', signal => request<{versions?: VersionRow[]}>(url, {signal}), value => {
      const rows = Array.isArray(value.versions) ? value.versions : [];
      versions.value = rows.filter(row => row && typeof row.id === 'string');
    });
  }

  function loadHistory() {
    return reads.run('history', signal => listEvaluations(
      scope.projectId, scope.algorithmId, {offset: 0, limit: 10}, signal,
    ), value => {
      history.value = Array.isArray(value.items) ? value.items : [];
      historyTotal.value = typeof value.total === 'number' ? value.total : 0;
    });
  }

  function preview() {
    eligibility.value = undefined;
    submitError.value = '';
    const reference = form.selectionRef.trim();
    if (!canPreview.value) return Promise.resolve();
    return reads.run('eligibility', signal => previewEligibility(
      scope.projectId, scope.algorithmId,
      {version_ids: selected.value, selection_ref: reference}, signal,
    ), value => { eligibility.value = value; });
  }

  async function submit() {
    if (!canSubmit.value) return;
    submitError.value = '';
    requestId.value = requestId.value || newRequestId();
    if (!UUID4.test(requestId.value)) {
      submitError.value = '当前浏览器无法生成安全的请求身份，请刷新后重试。';
      return;
    }
    try {
      reads.busy.submit = true;
      const result = await createEvaluation(scope.projectId, scope.algorithmId, {
        name: form.name.trim(), description: form.description.trim(),
        version_ids: selected.value, selection_ref: form.selectionRef.trim(),
        protocol: form.protocol, operating_conf: form.operatingConf,
        iou_thresholds: thresholds.value, request_id: requestId.value,
      });
      submitted.value = {
        batchId: result.batch_id, imageCount: result.image_count,
        evaluations: Array.isArray(result.evaluations) ? result.evaluations.length : 0,
      };
      await loadHistory();
    } catch (error) {
      submitError.value = browseError(error);
    } finally {
      reads.busy.submit = false;
    }
  }

  watch([() => form.selectionRef, selected], () => { eligibility.value = undefined; });
  watch(() => [scope.projectId, scope.algorithmId], () => {
    selected.value = [];
    eligibility.value = undefined;
    submitted.value = undefined;
    void loadVersions();
    void loadHistory();
  });

  return {
    reads, versions, selected, eligibility, history, historyTotal, form, counts,
    canPreview, canSubmit, submitted, submitError, thresholds, loadVersions, loadHistory, preview, submit,
  };
}
