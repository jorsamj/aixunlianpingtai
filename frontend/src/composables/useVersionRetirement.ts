/** One owner for the retirement panel state: preflight, persisted status, derived facts. */
import {computed, ref, watch, type Ref} from 'vue';
import {useReadScope} from './useReadScope';
import {
  cacheReferenceLabel,
  readRetirementPreflight,
  readRetirementStatus,
  retirementBlockerText,
  type RetirementAction,
  type RetirementDiagnosis,
  type RetirementObjectEvidence,
  type RetirementPreflight,
} from '../api/version-retirement';

export type RetirementPanelProps = {
  projectId: string;
  algorithmId: string;
  currentVersionId?: string;
  versionId?: string;
};

export function useVersionRetirement(props: RetirementPanelProps, context: {signal: AbortSignal}) {
  const reads = useReadScope(context);
  const preflight = ref<RetirementPreflight>();
  const diagnosis = ref<RetirementDiagnosis>();
  const action = ref<RetirementAction>('delete_version');

  const hasVersion = computed(() => Boolean(props.versionId));
  const canOfferRollback = computed(() => Boolean(props.versionId && props.currentVersionId));

  function assertIdentity(projectId: string, algorithmId: string, enabled: unknown) {
    if (enabled !== false || projectId !== props.projectId || algorithmId !== props.algorithmId)
      throw new Error('退役诊断回执身份不一致');
  }

  function loadPreflight() {
    const versionId = props.versionId;
    if (!versionId) return Promise.resolve();
    preflight.value = undefined;
    return reads.run('preflight', signal => readRetirementPreflight(
      props.projectId, props.algorithmId,
      {action: action.value, expectedCurrentVersionId: props.currentVersionId || '', versionId},
      signal,
    ), value => {
      assertIdentity(value.identity.project_id, value.identity.algorithm_id, value.execution_enabled);
      preflight.value = value;
    });
  }

  function loadStatus() {
    const operationId = diagnosis.value?.operation?.operation_id;
    return reads.run('status', signal => readRetirementStatus(
      props.projectId, props.algorithmId,
      operationId ? {operationId} : {includeLatest: true}, signal,
    ), value => {
      assertIdentity(value.project_id, value.algorithm_id, value.execution_enabled);
      diagnosis.value = value;
    });
  }

  watch(action, () => { void loadPreflight(); });

  const nothingToRelease = computed(() =>
    (preflight.value?.exclusive_object_evidence.length ?? 0) === 0 &&
    (preflight.value?.external_weight_ids.length ?? 0) === 0);

  const exclusives = computed<RetirementObjectEvidence[]>(() => preflight.value?.exclusive_object_evidence ?? []);
  const shared = computed<RetirementObjectEvidence[]>(() => preflight.value?.shared_object_evidence ?? []);
  const unknown = computed<RetirementObjectEvidence[]>(() => preflight.value?.unknown_object_evidence ?? []);

  const cacheInventory = computed(() => (preflight.value?.cache_references ?? []).flatMap(entry => {
    const label = cacheReferenceLabel(entry.kind);
    return label && typeof entry.count === 'number' && Number.isSafeInteger(entry.count) && entry.count > 0
      ? [{label, count: entry.count}]
      : [];
  }));

  /** Cache completeness in business words; never implies "no cache" when unknown. */
  const cacheStateLabel = computed(() => {
    switch (preflight.value?.cache_reference_state) {
      case 'NONE': return '无';
      case 'REFERENCED': return '有引用';
      default: return '未知';
    }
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
    reads, preflight, diagnosis, action, hasVersion, canOfferRollback,
    exclusives, shared, unknown, cacheInventory, cacheStateLabel, objectCandidates,
    rollbackIsAdjacent, blockers, warnings, productionBlocked,
    nothingToRelease, canConfirm, confirmDisabledReason,
    loadPreflight, loadStatus,
  };
}

export type VersionRetirementPanel = ReturnType<typeof useVersionRetirement> & {versionId?: Ref<string | undefined>};
