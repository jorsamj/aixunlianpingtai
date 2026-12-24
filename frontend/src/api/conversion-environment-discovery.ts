import {request} from '../app/http';

export interface ConversionDiscoveryQuery {
  mode?: 'local'|'remote'|'agent';
  kind?: string;
  chip?: string;
  precision?: string;
  resource_id?: string;
  node_id?: string;
  environment_id?: string;
  live_remote?: boolean;
}
export interface ConversionDiscoveryCapability {
  chip: string;
  precisions: string[];
  evidence_source: string;
}
export interface ConversionDiscoveryCandidate {
  candidate_id: string;
  source: 'local'|'remote'|'agent';
  mode: 'local'|'remote'|'agent';
  kind: string;
  resource_id: string;
  node_id: string;
  environment_id: string;
  display_name: string;
  sdk_version: string;
  targets: string[];
  chip_capabilities: ConversionDiscoveryCapability[];
  state: 'available'|'checking'|'not_checked'|'expired'|'unavailable';
  reason_code: string;
  reason: string;
  observed_at: string;
  expires_at: string;
  evidence_source: string;
  selectable: boolean;
}
export interface ConversionDiscoveryResult {
  ok: true;
  project_id: string;
  read_only: true;
  observed_at: string;
  total: number;
  matched: number;
  items: ConversionDiscoveryCandidate[];
  failures: {source?: string; resource_id?: string; node_id?: string; code?: string; message?: string}[];
  counts: Record<string, number>;
}

// This endpoint is a read-only candidate query. It never saves resources,
// triggers SDK detection, migrates legacy keys or starts a conversion.
export async function discoverConversionEnvironments(
  projectId: string, query: ConversionDiscoveryQuery, signal: AbortSignal,
): Promise<ConversionDiscoveryResult> {
  const value = await request<ConversionDiscoveryResult>(
    `/api/v66/projects/${encodeURIComponent(projectId)}/conversion-environment/discover`,
    {method:'POST',body:JSON.stringify(query),signal},
  );
 const counts=value?.counts;
 if(value?.ok!==true||value.read_only!==true||value.project_id!==projectId||
     !Number.isSafeInteger(value.total)||value.total<0||
     !Number.isSafeInteger(value.matched)||value.matched<0||value.matched>value.total||
     !Array.isArray(value.items)||value.items.length!==value.matched||!Array.isArray(value.failures)||
     value.items.length>200||new Set(value.items.map(item=>item.candidate_id)).size!==value.items.length||
     value.items.some(item=>!item.candidate_id||!['local','remote','agent'].includes(item.mode)||
       !['available','checking','not_checked','expired','unavailable'].includes(item.state)||
       !Array.isArray(item.targets)||!Array.isArray(item.chip_capabilities))||
     !counts||typeof counts!=='object'||
     Object.keys(counts).some(key=>!Number.isSafeInteger(counts[key])||counts[key]<0)||
     Object.entries(counts).some(([state,count])=>typeof count==='number'&&
       count!==value.items.filter(item=>item.state===state).length))
    throw new Error('转换环境发现响应身份或格式无效');
  return value;
}
