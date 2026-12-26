import {request} from '../app/http';

export const conversionDiscoverySources=['resources','resource_file','remote_runtime','agent','agent_registry','local_runtime'] as const;
export type ConversionDiscoverySource=typeof conversionDiscoverySources[number];
export interface ConversionDiscoveryQuery {
  mode?: 'local'|'remote'|'agent';
  kind?: string;
  sdk_version?: string;
  source?: ConversionDiscoverySource;
  chip?: string;
  precision?: string;
  resource_id?: string;
  node_id?: string;
  environment_id?: string;
  live_remote?: boolean;
  limit?: number;
  offset?: number;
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
  query: {mode:'local'|'remote'|'agent'|null;kind:string;sdk_version:string;source:ConversionDiscoverySource|'';chip:string;precision:string;resource_id:string;node_id:string;environment_id:string;live_remote:boolean;limit:number;offset:number};
  total: number;
  matched: number;
  page: {limit:number;offset:number;returned:number;has_more:boolean};
  items: ConversionDiscoveryCandidate[];
  failures: {source?: ConversionDiscoverySource; resource_id?: string; node_id?: string; code?: string; message?: string}[];
  target_notices: {template_id:string;name:string;state:'unavailable';reason_code:string;reason:string}[];
  counts: Record<string, number>;
  scope?: {resources_snapshot:string;agent_registry:string;local_runtime:string;configured_python:string;configured_containers:string;live_remote:string};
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
 const states=['available','checking','not_checked','expired','unavailable'];
 const expectedQuery={mode:query.mode??null,kind:query.kind??'',sdk_version:query.sdk_version??'',source:query.source??'',chip:query.chip??'',precision:query.precision??'',
   resource_id:query.resource_id??'',node_id:query.node_id??'',environment_id:query.environment_id??'',live_remote:query.live_remote??false,
   limit:query.limit??100,offset:query.offset??0};
 const echoed=value?.query;
 const page=value?.page;
 const stringFields=['candidate_id','source','mode','kind','resource_id','node_id','environment_id','display_name',
   'sdk_version','state','reason_code','reason','observed_at','expires_at','evidence_source'] as const;
 if(value?.ok!==true||value.read_only!==true||value.project_id!==projectId||
     !Number.isSafeInteger(value.total)||value.total<0||
     !Number.isSafeInteger(value.matched)||value.matched<0||value.matched>value.total||
     !Array.isArray(value.items)||!Array.isArray(value.failures)||
     !page||typeof page!=='object'||page.limit!==expectedQuery.limit||page.offset!==expectedQuery.offset||
     !Number.isSafeInteger(page.returned)||page.returned!==value.items.length||typeof page.has_more!=='boolean'||
     page.has_more!==(page.offset+page.returned<value.matched)||page.returned>page.limit||
     page.offset+page.returned>value.matched||(page.has_more&&page.returned!==page.limit)||
     (!page.has_more&&page.returned!==Math.max(0,Math.min(page.limit,value.matched-page.offset)))||
     !value.observed_at||!echoed||typeof echoed!=='object'||
     Object.keys(expectedQuery).some(key=>echoed[key as keyof typeof echoed]!==expectedQuery[key as keyof typeof expectedQuery])||
     value.items.length>200||new Set(value.items.map(item=>item.candidate_id)).size!==value.items.length||
     value.items.some(item=>!item||stringFields.some(key=>typeof item[key]!=='string')||
       !item.candidate_id||!['local','remote','agent'].includes(item.source)||
       !['local','remote','agent'].includes(item.mode)||
       !['available','checking','not_checked','expired','unavailable'].includes(item.state)||
       typeof item.selectable!=='boolean'||(item.selectable&&item.state!=='available')||
       !Array.isArray(item.targets)||!item.targets.every(target=>typeof target==='string')||
       !Array.isArray(item.chip_capabilities)||!item.chip_capabilities.every(cap=>cap&&typeof cap==='object'&&
         typeof cap.chip==='string'&&cap.chip&&typeof cap.evidence_source==='string'&&
         Array.isArray(cap.precisions)&&cap.precisions.every(p=>typeof p==='string'))||
       !Number.isFinite(Date.parse(item.observed_at))&&item.observed_at!==''||
       (item.expires_at!==''&&!Number.isFinite(Date.parse(item.expires_at)))||
       (item.expires_at!==''&&item.observed_at!==''&&Date.parse(item.expires_at)<=Date.parse(item.observed_at)))||
     !counts||typeof counts!=='object'||
     states.some(state=>!Number.isSafeInteger(counts[state])||counts[state]<0)||
     Object.keys(counts).some(key=>!states.includes(key))||
     Object.entries(counts).some(([state,count])=>typeof count==='number'&&
       count!==value.items.filter(item=>item.state===state).length)||
     !value.failures.every(failure=>failure&&typeof failure==='object'&&
       ['source','resource_id','node_id','code','message'].every(key=>{
         const field=failure[key as keyof typeof failure];return field===undefined||typeof field==='string';
       })&&(failure.source===undefined||conversionDiscoverySources.includes(failure.source as ConversionDiscoverySource)))||
     !Array.isArray(value.target_notices)||!value.target_notices.every(notice=>notice&&typeof notice==='object'&&
       typeof notice.template_id==='string'&&typeof notice.name==='string'&&notice.state==='unavailable'&&
       typeof notice.reason_code==='string'&&typeof notice.reason==='string')||
     (value.scope!==undefined&&(!value.scope||typeof value.scope!=='object'||
       ['resources_snapshot','agent_registry','local_runtime','configured_python','configured_containers','live_remote'].some(key=>{
         const state=value.scope![key as keyof NonNullable<typeof value.scope>];
         return typeof state!=='string'||!['read','not_requested','unavailable','not_configured','no_target'].includes(state);
       }))))
    throw new Error('转换环境发现响应身份或格式无效');
  return value;
}
