/** One owner for the retirement panel state: preflight, persisted status, derived facts. */
import {computed, ref, watch} from 'vue';
import {useReadScope} from './useReadScope';
import {
  cacheReferenceLabel,
  normalizeRetirementDiagnosis,
  normalizeRetirementPreflight,
  readRetirementPreflight,
  readRetirementStatus,
  retirementBlockerText,
  RetirementContractError,
  type RetirementAction,
  type RetirementDiagnosis,
  type RetirementEvidencePresence,
  type RetirementObjectEvidence,
  type RetirementPreflight,
} from '../api/version-retirement';

export type RetirementPanelProps = {
  projectId: string;
  algorithmId: string;
  currentVersionId?: string;
  versionId?: string;
};

const EMPTY_PRESENCE: RetirementEvidencePresence = {
  objects: false, objectClasses: false, weights: false,
  cache: false, activeReferences: false, deployments: false,
};

export function useVersionRetirement(props: RetirementPanelProps, context: {signal: AbortSignal}) {
  const reads = useReadScope(context);
  const preflight = ref<RetirementPreflight>();
  const presence = ref<RetirementEvidencePresence>(EMPTY_PRESENCE);
  const missingEvidence = ref<string[]>([]);
  const diagnosis = ref<RetirementDiagnosis>();
  const action = ref<RetirementAction>('delete_version');

  const canOfferRollback = computed(() => Boolean(props.versionId && props.currentVersionId));

  function assertIdentity(projectId: string, algorithmId: string) {
    if (projectId !== props.projectId || algorithmId !== props.algorithmId)
      throw new RetirementContractError('退役诊断回执身份与当前算法不一致');
  }

  function loadPreflight() {
    const versionId = props.versionId;
    if (!versionId) return Promise.resolve();
    preflight.value = undefined;
    presence.value = EMPTY_PRESENCE;
    missingEvidence.value = [];
    // The identity of this read: a late response for another version must not be
    // applied, even if it arrives after the user switched again.
    const requested = {projectId: props.projectId, algorithmId: props.algorithmId,
      versionId, currentVersionId: props.currentVersionId || '', action: action.value};
    return reads.run('preflight', signal => readRetirementPreflight(
      props.projectId, props.algorithmId,
      {action: action.value, expectedCurrentVersionId: props.currentVersionId || '', versionId},
      signal,
    ), raw => {
      if (props.projectId !== requested.projectId || props.algorithmId !== requested.algorithmId
        || props.versionId !== requested.versionId || action.value !== requested.action) return;
      const view = normalizeRetirementPreflight(raw);
      assertIdentity(view.preflight.identity.project_id, view.preflight.identity.algorithm_id);
      preflight.value = view.preflight;
      presence.value = view.presence;
      missingEvidence.value = view.missingEvidence;
    });
  }

  function loadStatus() {
    const operationId = diagnosis.value?.operation?.operation_id;
    const projectId = props.projectId;
    const algorithmId = props.algorithmId;
    return reads.run('status', signal => readRetirementStatus(
      projectId, algorithmId,
      operationId ? {operationId} : {includeLatest: true}, signal,
    ), raw => {
      const view = normalizeRetirementDiagnosis(raw);
      assertIdentity(view.project_id, view.algorithm_id);
      diagnosis.value = view;
    });
  }

  watch(action, () => { void loadPreflight(); });
  // A project or version switch must refresh both reads; identical values never
  // refetch, so an ordinary re-render cannot duplicate preflight requests.
  watch(() => [props.projectId, props.algorithmId, props.versionId, props.currentVersionId], (
    next, previous,
  ) => {
    if (next.every((value, index) => value === previous[index])) return;
    diagnosis.value = undefined;
    void loadPreflight();
    void loadStatus();
  });

  const nothingToRelease = computed(() =>
    (preflight.value?.exclusive_object_evidence.length ?? 0) === 0 &&
    (preflight.value?.external_weight_ids.length ?? 0) === 0);

  const exclusives = computed<RetirementObjectEvidence[]>(() => preflight.value?.exclusive_object_evidence ?? []);
  const shared = computed<RetirementObjectEvidence[]>(() => preflight.value?.shared_object_evidence ?? []);
  const unknown = computed<RetirementObjectEvidence[]>(() => preflight.value?.unknown_object_evidence ?? []);

  /** Object counts are only shown when the response actually carried them. */
  const objectClassesProvided = computed(() => presence.value.objectClasses);

  const cacheInventory = computed(() => (preflight.value?.cache_references ?? []).flatMap(entry => {
    const label = cacheReferenceLabel(entry.kind);
    return label && typeof entry.count === 'number' && Number.isSafeInteger(entry.count) && entry.count > 0
      ? [{label, count: entry.count}]
      : [];
  }));

  /** Cache completeness in business words; never implies "no cache" when unknown. */
  const cacheStateLabel = computed(() => {
    if (!presence.value.cache) return '未知（该回执未提供）';
    switch (preflight.value?.cache_reference_state) {
      case 'NONE': return '无';
      case 'REFERENCED': return '有引用';
      default: return '未知';
    }
  });

  const weightsLabel = computed(() => {
    if (!presence.value.weights) return '未提供';
    const ids = preflight.value?.external_weight_ids ?? [];
    return ids.length ? ids.join('、') : '无已证明的 Weight';
  });

  /**
   * Aggregate diagnostics for objects whose reference identity is unproven. These
   * are the *reason* an object cannot be cleaned, so they stay visible.
   */
  const objectCandidates = computed(() => {
    const fields: [keyof RetirementObjectEvidence, string][] = [
      ['legacy_publication_candidates', '有历史发布引用候选的制品'],
      ['aliased_catalog_candidates', '有同址 OSS 制品引用候选的制品'],
      ['aliased_publication_candidates', '有同址 OSS 历史发布引用候选的制品'],
    ];
    const rows = preflight.value?.unknown_object_evidence ?? [];
    return fields.flatMap(([field, label]) => {
      const count = rows.filter(row => Number(row[field] ?? 0) > 0).length;
      return count ? [{label, count}] : [];
    });
  });

  /** The server field decides; an identical target is the only local fallback. */
  const rollbackIsAdjacent = computed(() => {
    const current = preflight.value;
    if (!current) return false;
    if (current.rollback_target_is_previous) return true;
    return Boolean(current.authoritative_previous_version_id
      && current.requested_target_version_id === current.authoritative_previous_version_id);
  });

  const blockers = computed(() => (preflight.value?.blockers ?? []).map(blocker => ({
    code: blocker.code,
    detail: blocker.detail || '',
    text: retirementBlockerText(blocker),
  })));

  const warnings = computed(() => (preflight.value?.warnings ?? []).map(blocker => ({
    code: blocker.code,
    detail: blocker.detail || '',
    text: retirementBlockerText(blocker),
  })));

  const productionBlocked = computed(() => preflight.value?.production_blocked_references ?? []);

  /**
   * The server pins `execution_enabled=false` while D12 stays closed, so the panel
   * never offers an executable confirm. Keeping this as a computed (instead of an
   * inline `false` in the template) documents where a future release must change
   * the contract: the button can only light up when the server says so.
   */
  const canConfirm = computed(() => preflight.value?.execution_enabled === true);

  const confirmDisabledReason = computed(() => {
    if (!preflight.value) return '正在收集预检证据';
    if (!preflight.value.preflight_passed) return '预检未通过，暂不能执行退役';
    return '正式退役执行尚未开放（需完成远端删除与本地事务失败的恢复验收）';
  });

  return {
    reads, preflight, presence, missingEvidence, diagnosis, action, canOfferRollback,
    exclusives, shared, unknown, objectClassesProvided,
    cacheInventory, cacheStateLabel, weightsLabel, objectCandidates,
    rollbackIsAdjacent, blockers, warnings, productionBlocked,
    nothingToRelease, canConfirm, confirmDisabledReason,
    loadPreflight, loadStatus,
  };
}
