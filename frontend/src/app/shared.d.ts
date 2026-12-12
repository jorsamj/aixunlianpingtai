declare module '*static/modules/api.js' {
  export function messageFromApiError(error:Record<string,unknown>):string;
  export function withRequestDeadline<T>(operation:(signal:AbortSignal)=>Promise<T>,options:{signal?:AbortSignal;mutation?:boolean;timeoutMs?:number}):Promise<T>;
}
declare module '*static/auth-session.js' {}

declare module '*static/modules/annotation-trial.js' {
  export function mountTrial(root:HTMLElement,response:unknown,options:{
    labels:{code:string;display_name_zh?:string}[];compareUrl:string;
    active:()=>boolean;signal:AbortSignal;request:(url:string,options?:RequestInit)=>Promise<unknown>;
  }):Promise<()=>void>;
}
declare module '*static/modules/annotation-ambiguity.js' {
  import type {ReviewCandidate} from '../api/ai-review';
  import type {MaterialBox} from '../types/materials';
  export function aiPlanKeepAmbiguousLabel60(item:ReviewCandidate,options:{mode:'auto'|'manual';label:string;threshold:number}):
    {reason:string}|{boxes:MaterialBox[];removed:number;fallbackGroups:number;revision:number};
}
declare module '*static/modules/cleaning.js' {
  export function cleanTaskView(task:object):{active:boolean;canRetry:boolean;statusText:string;runtimeText:string;percent:number};
  export function cleanScopeRequest(scope:string,ids:string[],options:{
    labels:string[];annotationState:string;filters:{query?:string;dataset_id?:string};selectionMode:'filtered'|'explicit';excludedIds?:string[];
  }):{selection_mode:string;clean_scope:string;image_ids:string[];selection_spec:object};
}

declare module '*static/modules/annotation-task-view.js' {
  export interface AnnotationTaskViewModel {
    status: string;
    statusText: string;
    percent: number;
    completed: number;
    total: number;
    failed: number;
    remaining: number;
    generated: number;
    boxes: number;
    progressText: string;
    queuePosition: number;
    waitReason: string;
    workerId: string;
    attempt: number;
    runtimeText: string;
    executionText: string;
    active: boolean;
    canCancel: boolean;
    canReview: boolean;
    canRetry: boolean;
    canRecoverReview: boolean;
    accepted: boolean | null;
    error: string;
  }
  export function annotationTaskView(task: Record<string, unknown>): AnnotationTaskViewModel;
}

// Existing legacy status/eligibility projection for training jobs. Reused so
// the native page never re-derives pause/resume/delete permissions.
declare module '*static/modules/training-list-status.js' {
 export function groupStatus(job: unknown): string;
 export function statusBucket(job: unknown): string;
 export function trainingTaskStatusCounts(jobs: unknown[]): Record<string,number>;
}
declare module '*static/modules/training-task-runtime.js' {
  export function visibleTrainingJobs<T>(jobs:T[]):T[];
  export function trainingBatchActionEligible(
    job: Record<string, unknown>, action: 'pause' | 'resume' | 'stop' | 'delete' | string,
  ): boolean;
}
declare module '*static/modules/task-runtime-truth.js' {
  export function trainingDisplayStatus(task: Record<string, unknown>): string;
}

declare module '*static/modules/annotation-geometry-adapter.js' {
  import type {AiEditorBox} from '../types/ai-editor';
  export function toAnno(box:{id:string;x1:number;y1:number;x2:number;y2:number;label:string},size:{width:number;height:number}):{target:{selector:{geometry:{x:number;y:number;w:number;h:number}}}};
  export function withLegacyBoxIdentities(boxes:Partial<AiEditorBox>[],options:{imageId:string}):AiEditorBox[];
}
declare module '*static/modules/annotorious-editor.js' {
  import type {AiEditorBox,AiEditorDomRefs,AiEditorSnapshot} from '../types/ai-editor';
  import type {ReviewLabel} from '../api/ai-review';
  interface Kernel {
    sync(value:{label?:ReviewLabel|null;locked?:boolean;selectedId?:string|number|null}):void;
    select(id:string|number):boolean;deleteSelected():boolean;reclassSelected(label:string):boolean;
    setMode(mode:string):void;setVisibility(value:boolean):void;setClassFilter(codes:string[]|null):void;
    fit():void;zoom(delta:number):void;resetZoom():void;flush():boolean;destroy():void;
    snapshot():NonNullable<AiEditorSnapshot['view']>;
  }
  interface EditorOptions extends AiEditorDomRefs {
    signal:AbortSignal;getBoxes():AiEditorBox[];getLabels():ReviewLabel[];getLabel():ReviewLabel|null;
    isActive():boolean;onCommit(boxes:AiEditorBox[]):void;onSelect(id:string|null):void;
    onSave():void;onNavigate?(delta:number):void;onUndo():void;onRedo():void;onChooseLabel(label:ReviewLabel):void;
    shortcutLabel?(key:string):ReviewLabel|undefined;
    onError(error:unknown):void;onViewportChange(view:{scale:number}):void;
    onModeChange(mode:string):void;onVisibilityChange(visible:boolean):void;
  }
  export function createAnnotoriousEditor(options:EditorOptions):Promise<Kernel>;
}

declare module '*static/modules/annotation-workbench.js' {
  import type {AiEditorBox} from '../types/ai-editor';
  export function annotationSavePayload(input:{
    annotation:{version:number};image:{content_sha256:string};boxes:AiEditorBox[];
    reviewedLabelCodes:string[];confirmEmpty:boolean;
  }): {boxes:AiEditorBox[];annotation_state:'annotated'|'confirmed_empty'|'unannotated';expected_version:number;source_content_sha256:string;reviewed_label_codes:string[]};
}
declare module '*static/modules/service-node-runtime.js' {
  export function heartbeatAgeText(age: unknown, status?: string): string;
  export function nodeStatusMeta(status?: string): { label: string; className: string };
}
