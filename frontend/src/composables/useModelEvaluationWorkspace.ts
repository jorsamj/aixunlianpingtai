/** State and business ordering for the independent evaluation workspace. */
import {computed, nextTick, reactive, ref, watch} from 'vue';
import {browseError} from '../api/model-browse';
import {
  createEvaluation, listEvaluations, previewEligibility,
  type EvaluationEligibility, type EvaluationRun,
} from '../api/model-evaluation';
import {request} from '../app/http';
import {useReadScope} from './useReadScope';
import {
  EVALUATION_PURPOSE, evaluationDraftScope, evaluationJournalKeys, modelSetKey,
  type EvaluationDraftIdentity,
} from './evaluationScope';

type VersionRow = {id: string; version_name?: string; framework?: string; training_status?: string;
  model_sha256?: string};

export type EvaluationSelection = {
  reference: string; count: number; ids: string[]; summary: Record<string, unknown> | null;
};

const UUID4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const EMPTY_SELECTION: EvaluationSelection = {reference: '', count: 0, ids: [], summary: null};

export function useModelEvaluationWorkspace(
  scopeOf: () => {projectId: string; algorithmId: string; operator?: string},
  context: {signal: AbortSignal}) {
  const reads = useReadScope(context);
  const projectId = computed(() => String(scopeOf().projectId || ''));
  const algorithmId = computed(() => String(scopeOf().algorithmId || ''));
  // The operator is read from the live session: a static snapshot would let two
  // signed-in users inherit each other's evaluation draft.
  const operator = computed(() => String(scopeOf().operator || ''));

  const versions = ref<VersionRow[]>([]);
  const selected = ref<string[]>([]);
  const eligibility = ref<EvaluationEligibility>();
  const history = ref<EvaluationRun[]>([]);
  const historyTotal = ref(0);
  const submitError = ref('');
  //: A scope-level notice (for example "the target model set changed"). It lives
  //: outside the submit error so a later preview or submit cannot silently erase the
  //: reason the previous confirmation was dropped.
  const scopeNotice = ref('');
  const submitted = ref<{batchId: string; imageCount: number; evaluations: number}>();
  const form = reactive({
    name: '', description: '', selectionRef: '', protocol: 'blind_detection_v1',
    operatingConf: 0.25, iouThresholds: '0.5,0.75',
  });
  /** The frozen selection the existing SEL workbench confirmed, plus its receipt. */
  const selection = ref<EvaluationSelection>({...EMPTY_SELECTION});

  /** The SEL identity of this evaluation cohort; never a fabricated training scope. */
  const pickerIdentity = computed<Record<string, unknown>>(() => {
    const framework = versions.value.find(row => row.id === selected.value[0])?.framework;
    return {
      algorithm_asset_id: algorithmId.value,
      // One frozen cohort serves every selected version, so it is only bound to a
      // version when exactly one is chosen; otherwise the cohort stays version free
      // and the model owner resolves the class scope from the target set below.
      base_version_id: selected.value.length === 1 ? selected.value[0] : '',
      train_labels: [] as string[],
      framework: framework || 'ultralytics',
      model: '',
      history_policy: 'new_for_algorithm',
      // The target set is declared so the model owner - not the client - resolves
      // the class scope. The evaluation purpose itself is bound to the combined
      // cohort, never to an individual source freeze.
      evaluation_model_version_ids: [...selected.value],
    };
  });
  const draftIdentity = computed<EvaluationDraftIdentity>(() => ({
    projectId: projectId.value,
    algorithmId: algorithmId.value,
    operator: operator.value,
    versionIds: selected.value,
    baseVersionId: String(pickerIdentity.value.base_version_id || ''),
    framework: String(pickerIdentity.value.framework || ''),
    historyPolicy: String(pickerIdentity.value.history_policy || ''),
  }));
  /** The one draft scope the SEL picker keys its frozen journals by. */
  const draftScope = computed(() => evaluationDraftScope(draftIdentity.value));
  const journalKeys = computed(() => evaluationJournalKeys(draftIdentity.value));

  // The evaluation draft lives at one key per (project, algorithm, operator) so a
  // reload can restore it before the model list arrives; the stored model set is
  // then compared with the live one instead of being trusted.
  const draftStorageKey = computed(() => 'model-evaluation-draft:' + JSON.stringify([
    projectId.value, algorithmId.value, operator.value, EVALUATION_PURPOSE,
  ]));
  let restoring = true;
  // Programmatic restores assign the model set too; their flush must not be read
  // as a user edit that invalidates the draft it just restored.
  let suppressSelectionWatch = 0;
  async function suppressSelectionFlush() {
    suppressSelectionWatch += 1;
    await nextTick();
    suppressSelectionWatch = Math.max(0, suppressSelectionWatch - 1);
  }

  function selectableVersions(): Set<string> {
    return new Set(versions.value.map(row => row.id));
  }

  function invalidateSelection(message: string) {
    removeJournals(draftIdentity.value);
    selection.value = {...EMPTY_SELECTION};
    form.selectionRef = '';
    eligibility.value = undefined;
    if (message) scopeNotice.value = message;
  }

  /** Remove exactly this scope's SEL drafts; never a fuzzy substring of another. */
  function removeJournals(identity: EvaluationDraftIdentity) {
    try {
      for (const key of evaluationJournalKeys(identity)) sessionStorage.removeItem(key);
    } catch {
      // Storage cleanup is best effort; the server receipt stays authoritative.
    }
  }

  function persistDraft() {
    if (restoring) return;
    try {
      sessionStorage.setItem(draftStorageKey.value, JSON.stringify({
        modelSet: modelSetKey(selected.value),
        versionIds: [...selected.value],
        name: form.name, description: form.description,
        protocol: form.protocol, operatingConf: form.operatingConf,
        iouThresholds: form.iouThresholds,
        selection: selection.value,
      }));
    } catch {
      // Storage is a convenience; the server receipt remains the evidence.
    }
  }

  function restoreSelection() {
    try {
      const raw = JSON.parse(sessionStorage.getItem(draftStorageKey.value) || 'null');
      if (!raw || typeof raw !== 'object') return;
      const storedIds = Array.isArray(raw.versionIds)
        ? raw.versionIds.filter((id: unknown) => typeof id === 'string') : [];
      // A draft belongs to exactly the model set it was written for. Reordering the
      // same set is the same set; a different set cannot inherit its confirmation.
      if (storedIds.length && typeof raw.modelSet === 'string'
          && raw.modelSet !== modelSetKey(storedIds)) return;
      selected.value = storedIds;
      void suppressSelectionFlush();
      if (typeof raw.name === 'string') form.name = raw.name;
      if (typeof raw.description === 'string') form.description = raw.description;
      if (typeof raw.protocol === 'string' && raw.protocol) form.protocol = raw.protocol;
      if (Number.isFinite(raw.operatingConf)) form.operatingConf = Number(raw.operatingConf);
      if (typeof raw.iouThresholds === 'string') form.iouThresholds = raw.iouThresholds;
      const stored = raw.selection;
      if (stored && typeof stored.reference === 'string' && stored.reference) {
        selection.value = {
          reference: stored.reference,
          count: Number(stored.count) || 0,
          ids: Array.isArray(stored.ids) ? stored.ids.filter((id: unknown) => typeof id === 'string') : [],
          summary: stored.summary && typeof stored.summary === 'object' ? stored.summary : null,
        };
        form.selectionRef = stored.reference;
      }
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
    if (reference) scopeNotice.value = '';
    persistDraft();
  }

  function clearSelection() {
    removeJournals(draftIdentity.value);
    setSelection({...EMPTY_SELECTION});
  }

  const requestId = ref('');
  //: The exact intent the live UUID4 stands for. A different intent must never
  //: silently reuse it: the server would either reject it as a conflict or, worse,
  //: treat an unsubmitted request as the same one.
  const requestIntent = ref('');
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

  /** The server confirmation digest: no submit is possible without one. */
  const previewDigest = computed(() => String(eligibility.value?.preview_digest || ''));

  // Any presentation or setup edit makes an already-previewed scope stale. The
  // digest is dropped with the qualification, so submit can never send an old one.
  function currentIntent(): string {
    return JSON.stringify({
      name: form.name.trim(), description: form.description.trim(),
      version_ids: [...selected.value].sort(), selection_ref: selection.value.reference,
      protocol: form.protocol, operating_conf: form.operatingConf,
      iou_thresholds: thresholds.value,
    });
  }

  const canSubmit = computed(() =>
    canPreview.value && form.name.trim().length > 0
    && Boolean(eligibility.value?.final_image_count) && Boolean(previewDigest.value));

  const counts = computed(() => eligibility.value?.counts);

  function loadVersions() {
    const project = projectId.value, algorithm = algorithmId.value;
    const url = '/api/v12/projects/' + encodeURIComponent(project) + '/algorithms/' +
      encodeURIComponent(algorithm);
    return reads.run('versions', signal => request<{versions?: VersionRow[]}>(url, {signal}), value => {
      const rows = Array.isArray(value.versions) ? value.versions : [];
      versions.value = rows.filter(row => row && typeof row.id === 'string');
      const selectable = selectableVersions();
      const kept = selected.value.filter(id => selectable.has(id));
      if (kept.length !== selected.value.length) {
        selected.value = kept;
        if (!kept.length) invalidateSelection('原评测草稿的模型版本已不可用，请重新选择。');
      }
    });
  }

  const historyOffset = ref(0);
  const historyVersion = ref('');
  const historyStatus = ref('');
  const historyQuery = ref('');
  const historyPageSize = 10;

  function loadHistory(offset = historyOffset.value, versionId = historyVersion.value,
                       status = historyStatus.value, query = historyQuery.value) {
    // A DOM event passed by a template handler is never a page offset: keep the
    // numeric contract instead of requesting offset=NaN from the server.
    const numericOffset = typeof offset === 'number' && Number.isFinite(offset)
      ? offset : historyOffset.value;
    historyOffset.value = Math.max(0, numericOffset);
    historyVersion.value = versionId;
    historyStatus.value = status;
    historyQuery.value = query;
    const project = projectId.value, algorithm = algorithmId.value;
    return reads.run('history', signal => listEvaluations(
      project, algorithm,
      {offset: historyOffset.value, limit: historyPageSize, versionId, status, query}, signal,
    ), value => {
      history.value = Array.isArray(value.items) ? value.items : [];
      historyTotal.value = typeof value.total === 'number' ? value.total : 0;
      // A filter that shrinks the result set can leave the last page empty; return
      // to the first page instead of showing an empty table with a stale offset.
      if (!history.value.length && historyOffset.value > 0 && historyTotal.value > 0) {
        void loadHistory(0, versionId, status, query);
      }
    });
  }

  /** Apply the server-side filters from the first page; never filter client-side. */
  function applyHistoryFilters() {
    return loadHistory(0);
  }

  function preview() {
    eligibility.value = undefined;
    submitError.value = '';
    const reference = selection.value.reference;
    if (!canPreview.value) return Promise.resolve();
    return reads.run('eligibility', signal => previewEligibility(
      projectId.value, algorithmId.value,
      {version_ids: selected.value, selection_ref: reference,
       protocol: form.protocol, operating_conf: form.operatingConf,
       iou_thresholds: thresholds.value,
       name: form.name.trim(), description: form.description.trim()}, signal,
    ), value => { eligibility.value = value; });
  }

  async function submit() {
    if (!canSubmit.value) return;
    submitError.value = '';
    const intent = currentIntent();
    // The same request identity may only be replayed for the same intent. Editing
    // the form after an unknown result starts a new request, never the old UUID.
    if (requestId.value && requestIntent.value !== intent) {
      requestId.value = '';
    }
    requestId.value = requestId.value || newRequestId();
    requestIntent.value = intent;
    if (!UUID4.test(requestId.value)) {
      submitError.value = '当前浏览器无法生成安全的请求身份，请刷新后重试。';
      return;
    }
    try {
      reads.busy.submit = true;
      const result = await createEvaluation(projectId.value, algorithmId.value, {
        name: form.name.trim(), description: form.description.trim(),
        version_ids: selected.value, selection_ref: selection.value.reference,
        protocol: form.protocol, operating_conf: form.operatingConf,
        iou_thresholds: thresholds.value, request_id: requestId.value,
        preview_digest: previewDigest.value,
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
  }, {deep: true});

  watch(selected, (next, previous) => {
    if (restoring || suppressSelectionWatch) return;
    // A model set is a set: reordering the same versions is not a change.
    if (modelSetKey(next) === modelSetKey(previous)) return;
    const previousIdentity = {...draftIdentity.value, versionIds: [...previous]};
    if (selection.value.reference) {
      removeJournals(previousIdentity);
      invalidateSelection('评测模型已变化，请重新选择并确认评测素材。');
      return;
    }
    // No confirmed cohort yet: only this set's own leftover drafts are dropped.
    removeJournals(previousIdentity);
    persistDraft();
  });

  watch([() => selection.value.reference, selected, () => form.protocol,
         () => form.operatingConf, () => form.iouThresholds], () => {
    // Abort the in-flight preview and drop its result: a late response must never
    // re-establish a qualification for a range the user has already changed.
    reads.cancel('eligibility');
    eligibility.value = undefined;
    persistDraft();
  }, {deep: true});

  let previousOperator = operator.value;
  let previousProject = projectId.value;
  let previousAlgorithm = algorithmId.value;
  watch(draftStorageKey, () => {
    if (restoring) return;
    const operatorFillIn = !previousOperator && Boolean(operator.value);
    const scopeChanged = previousProject !== projectId.value || previousAlgorithm !== algorithmId.value;
    previousOperator = operator.value;
    previousProject = projectId.value;
    previousAlgorithm = algorithmId.value;
    if (operatorFillIn && !scopeChanged) {
      // A late session load turns "unknown operator" into the verified one. That is
      // not an account switch, so the live draft is migrated, never discarded.
      persistDraft();
      return;
    }
    suppressSelectionWatch += 1;
    selected.value = [];
    eligibility.value = undefined;
    submitted.value = undefined;
    requestId.value = '';
    restoreSelection();
    void suppressSelectionFlush();
    void loadVersions();
    void loadHistory();
  });

  watch([() => form.name, () => form.description, () => form.protocol,
         () => form.operatingConf, () => form.iouThresholds], persistDraft);

  async function initialize() {
    restoring = true;
    restoreSelection();
    void loadVersions();
    void loadHistory();
    await nextTick();
    restoring = false;
  }
  void initialize();

  return {
    reads, versions, selected, eligibility, history, historyTotal, historyOffset, historyVersion,
    historyStatus, historyQuery, historyPageSize, form, counts, projectId, algorithmId, operator,
    selection, pickerIdentity, draftScope, scopeNotice, setSelection, clearSelection, restoreSelection,
    canPreview, canSubmit, previewDigest, submitted, submitError, thresholds,
    loadVersions, loadHistory, applyHistoryFilters, preview, submit,
  };
}
