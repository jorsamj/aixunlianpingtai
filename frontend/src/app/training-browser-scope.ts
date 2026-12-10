import type {IterationSource} from '../api/training-iteration';

export function trainingBrowserScope(
  actorKey:string,
  projectId:string,
  algorithmId:string,
  source?:Pick<IterationSource,'versionId'|'evaluationId'|'candidateSetId'|'actionId'>,
):string {
  return JSON.stringify([
    'training-v2',actorKey,projectId,algorithmId,
    source?.versionId||'',source?.evaluationId||'',source?.candidateSetId||'',source?.actionId||'',
  ]);
}
