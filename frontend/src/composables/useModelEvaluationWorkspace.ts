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

export function useModelEvaluationWorkspace(
  scope: {projectId: string; algorithmId: string; operator?: string},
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
  /** The frozen selection the existing SEL workbench confirmed, plus its receipt. */
  const selection = ref<{reference: string; count: number; ids: string[]; summary: Record<string, unknown> | null}>({
    reference: '', count: 0, ids: [], summary: null,
  });

  const selectionStorageKey = () => 'model-evaluation-selection:' + JSON.stringify([
    scope.projectId, scope.algorithmId, scope.operator || '',
  ]);

  function restoreSelection() {
    try {
      const raw = JSON.parse(sessionStorage.getItem(selectionStorageKey()) || 'null');
      if (!raw || typeof raw.reference !== 'string') return;
      selection.value = {
        reference: raw.reference, count: Number(raw.count) || 0,
        ids: Array.isArray(raw.ids) ? raw.ids.filter((id: unknown) => typeof id === 'string') : [],
        summary: raw.summary && typeof raw.summary === 'object' ? raw.summary : null,
      };
      form.selectionRef = raw.reference;
    } catch {
      // A corrupt draft is ignored; the user simply selects again.
    }
  }

  function setSelection(value: {reference?: string; count?: number; ids?: string[];
                                summary?: Record<string, unknown> | null}) {
    const reference = typeof value.reference === 'string' ? value.reference : '';
    selection.value = {
      reference,
      count: Number(value.count) || 0,
      ids: Array.isArray(value.ids) ? value.ids.filter(id => typeof id === 'string') : [],
      summary: value.summary && typeof value.summary === 'object' ? value.summary : null,
    };
    form.selectionRef = reference;
    eligibility.value = undefined;
    try {
      if (reference) {
        sessionStorage.setItem(selectionStorageKey(), JSON.stringify(selection.value));
      } else {
        sessionStorage.removeItem(selectionStorageKey());
      }
    } catch {
      // Storage is a convenience; the server receipt remains the evidence.
    }
  }

  function clearSelection() {
    setSelection({reference: '', count: 0, ids: [], summary: null});
    // The frozen journals live under the evaluation draft scope; drop only those.
    const scopeKey = JSON.stringify(['model-evaluation', scope.projectId, scope.algorithmId]);
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (!key.startsWith('training-explicit:') && !key.startsWith('training-union:')) continue;
        if (key.includes(scopeKey.slice(1, -1))) sessionStorage.removeItem(key);
      }
      for (const key of Object.keys(sessionStorage)) {
        if (key.includes(scopeKey) && key.includes('model-evaluation')) {
          sessionStorage.removeItem(key);
        }
      }
    } catch {
      // Storage cleanup is best effort; the server receipt stays authoritative.
    }
  }

  /** The SEL identity of this evaluation cohort; never a fabricated training scope. */
  const pickerIdentity = computed(() => ({
    algorithm_asset_id: scope.algorithmId,
    // One frozen cohort serves every selected version, so it is only bound to a
    // version when exactly one is chosen; otherwise the cohort stays version free.
    base_version_id: selected.value.length === 1 ? selected.value[0] : '',
    train_labels: [] as string[],
    framework: versions.value.find(row => row.id === selected.value[0])?.framework || 'ultralytics',
    model: '',
    history_policy: 'new_for_algorithm',
  }));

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
    selected.value.length > 0 && /^trainselection_[0-9a-f]{32}$/.test(selection.value.reference));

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

  const historyOffset = ref(0);
  const historyVersion = ref('');
  const historyPageSize = 10;

  function loadHistory(offset = historyOffset.value, versionId = historyVersion.value) {
    historyOffset.value = Math.max(0, offset);
    return reads.run('history', signal => listEvaluations(
      scope.projectId, scope.algorithmId,
      {offset: historyOffset.value, limit: historyPageSize, versionId}, signal,
    ), value => {
      history.value = Array.isArray(value.items) ? value.items : [];
      historyTotal.value = typeof value.total === 'number' ? value.total : 0;
    });
  }

  function preview() {
    eligibility.value = undefined;
    submitError.value = '';
    const reference = selection.value.reference;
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
        version_ids: selected.value, selection_ref: selection.value.reference,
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

  // Any change to the model set, the frozen cohort or the protocol invalidates the
  // previous qualification: the confirmed range must match what is submitted.
  // A completed submission keeps its UUID4 for a safe replay of *that* request.
  // Changing the setup starts a genuinely new evaluation, which needs a new one.
  watch([() => form.name, () => selection.value.reference, selected], () => {
    if (!submitted.value) return;
    submitted.value = undefined;
    requestId.value = '';
  });

  // A frozen evaluation cohort is bound to the target model set: when the set
  // changes, the previous receipt is no longer consumable, so it is dropped with a
  // clear notice instead of being silently reused.
  watch(selected, (next, previous) => {
    if (!selection.value.reference) return;
    if (next.length === previous.length && next.every((value, index) => value === previous[index])) return;
    clearSelection();
    submitError.value = '评测模型已变化，请重新选择并确认评测素材。';
  });

  watch([() => selection.value.reference, selected, () => form.protocol,
         () => form.operatingConf, () => form.iouThresholds], () => {
    // Abort the in-flight preview and drop its result: a late response must never
    // re-establish a qualification for a range the user has already changed.
    reads.cancel('eligibility');
    eligibility.value = undefined;
  });
  watch(() => [scope.projectId, scope.algorithmId], () => {
    selected.value = [];
    eligibility.value = undefined;
    restoreSelection();
    submitted.value = undefined;
    void loadVersions();
    void loadHistory();
  });

  return {
    reads, versions, selected, eligibility, history, historyTotal, historyOffset, historyVersion,
    historyPageSize, form, counts,
    selection, pickerIdentity, setSelection, clearSelection, restoreSelection,
    canPreview, canSubmit, submitted, submitError, thresholds, loadVersions, loadHistory, preview, submit,
  };
}
