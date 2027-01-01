declare module '*static/modules/training-draft.js' { export function trainingConfigurationDefaults():any;
 export function createTrainingDraft(values?:any):any;
 export function trainingInheritedDefaults(algorithm?:any):any;
 export function trainingInheritedActual(algorithm?:any,versionId?:string):Record<string,any>;
 export function trainingBaseVersionFromAlgorithm(algorithm?:any):any;
 export function trainingDraftToRequest(draft:any,parameters?:any):any;
 export const TRAINING_IMGSZ_SOURCES: readonly ('default'|'preset'|'inherited'|'user'|'unknown')[];
 export function normalizeTrainingImgszSource(value?:any,fallback?:string):string;
 export function trainingImgszSourceLabel(value?:any):string;
 export const frozenRevisionKeys: readonly ('repository_revision'|'annotation_revision'|'usage_revision'|'negative_pool_revision'|'negative_confirmation_revision')[];
 export function frozenEdit(parent:{selection_ref:string;count:number},revision:object):any;
 export function frozenEditKey(actor:string,project:string,identity:Record<string,unknown>,role:string,kind:string):string;
 export function readFrozenEdit(storage:Storage,key:string):any;
 export function pendingFrozenEdit(edit:any):boolean;
 export function settledFrozenEdit(edit:any):{selection_ref:string;count:number}|null;
 export function confirmedFrozenExclusions(edit:any):string[]|null;
 export function frozenEditError(error:unknown,edit:any):string;
 export function changeFrozenExclusions(edit:any,ids:string[]):any;
 export function confirmFrozenEdit(edit:any,identity:Record<string,unknown>,options:{
   derive:(body:Record<string,unknown>)=>Promise<{selection_ref:string;count:number;role:string;parent_ref:string}>;
   write:(edit:any)=>void;requestId:()=>string;parentExpired?:boolean;
 }):Promise<{selection_ref:string;count:number}>;
}
declare module '*static/modules/training-submit.js' {
 export function benchmarkReuseContext(options?:any):any;
 export function collectTrainingAdmissionBlockers(options?:any):any;
 export function isCanonicalTrainingTaskId(value:any):boolean;
 export function supplementCandidateContext(options?:any):any;
 export function validateTrainingDevice(draft:any,devices?:any[],target?:any):any;
 export function trainingModePreset(mode:string,hasPrevious?:boolean):any;
 export function trainingModePresetFrom(mode:string,hasPrevious?:boolean,serverPresets?:any):any;
 export function trainingEffectiveImgsz(options?:any):number;
 export function buildTrainingStartPayload(options:any):any;
 export function validateTrainingCreatedResponse(body:any,taskId?:string,identity?:any):any;
}

declare module '*static/modules/training-material-summary-runtime.js' {
 export function removeResolvedTrainingMaterials(runtime:any,draft:any,imageIds:any[],diagnosis?:any):any;
}
