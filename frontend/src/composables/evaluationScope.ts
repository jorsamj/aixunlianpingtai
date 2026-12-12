/** One canonical scope for the independent-evaluation draft and its SEL journals.
 *
 * The SEL workbench keys every frozen journal by the exact tuple
 * `(draftScope, project, algorithm, base version, framework, history policy, role,
 * kind)` in `static/modules/training-draft.js`. Cleaning up "this evaluation's
 * drafts" therefore has to build the *same* tuple from the same inputs; a fuzzy
 * substring match over `sessionStorage` would delete other scopes' drafts (a
 * different operator, a different model set, or ordinary training) and would miss
 * its own when one input changes.
 *
 * Keeping the derivation here means the scope, the picker's remount key and the
 * exact cleanup keys cannot drift apart.
 */
export const EVALUATION_PURPOSE = 'model_evaluation';

export type EvaluationDraftIdentity = {
  projectId: string;
  algorithmId: string;
  operator: string;
  versionIds: string[];
  baseVersionId?: string;
  framework?: string;
  historyPolicy?: string;
};

/** A model set is a set: reordering the same versions is not a change. */
export function modelSetKey(versionIds: string[]): string {
  return JSON.stringify(Array.from(new Set(versionIds.filter(Boolean))).sort());
}

/** The draft scope: project, algorithm, operator, purpose and the model set. */
export function evaluationDraftScope(identity: EvaluationDraftIdentity): string {
  return JSON.stringify([
    'model-evaluation', identity.projectId, identity.algorithmId,
    identity.operator || '', EVALUATION_PURPOSE, modelSetKey(identity.versionIds),
  ]);
}

function frozenEditKey(scope: string, identity: EvaluationDraftIdentity,
                       kind: string): string {
  // Same field order and defaults as frozenEditKey() in training-draft.js.
  return 'training-frozen-edit:' + JSON.stringify([
    scope, identity.projectId, identity.algorithmId, identity.baseVersionId || '',
    identity.framework || '', identity.historyPolicy || 'new_for_algorithm', 'test', kind,
  ]);
}

/** Every journal key the SEL picker may write for exactly this draft scope. */
export function evaluationJournalKeys(identity: EvaluationDraftIdentity): string[] {
  const scope = evaluationDraftScope(identity);
  const keys = ['ordinary', 'project', 'algorithm'].map(kind => frozenEditKey(scope, identity, kind));
  keys.push('training-explicit:' + JSON.stringify([
    scope, identity.projectId, 'test', identity.algorithmId, 'selection']));
  keys.push('training-union:' + JSON.stringify([
    scope, identity.projectId, 'test', identity.algorithmId]));
  return keys;
}
