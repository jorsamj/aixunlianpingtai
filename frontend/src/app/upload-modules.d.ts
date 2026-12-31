declare module '*static/modules/uppy-image-view.js' {
  export interface ImageUppyEvent {
    type: string;
    totalFiles?: number;
    confirmedFiles?: number;
    uploadedCount?: number;
    failedCount?: number;
    chunkNumber?: number;
    chunkCount?: number;
    chunkSize?: number;
    loadedBytes?: number;
    totalBytes?: number;
    ratio?: number;
    response?: {batch_id?: string; uploaded?: unknown[]; failed?: unknown[]};
  }
  export interface ImageUppyUploadOptions {
    storageSourceId?: string;
    externalView?: boolean;
    beforeConfirmation?: () => boolean | Promise<boolean>;
    onEvent?: (event: ImageUppyEvent) => void;
    onCommitted?: (event: ImageUppyEvent & {files: File[]}) => void;
  }
  export interface ImageUploadRuntime {
    uploadFiles(files: File[], options?: ImageUppyUploadOptions): Promise<{
      totalFiles: number;
      confirmedFiles: number;
      uploaded: {id?: string; filename?: string}[];
      failed: {name?: string; filename?: string; reason?: string}[];
      batchIds: string[];
    } | null>;
  }
  export function mountImageUppyView(options: {
    target: HTMLElement;
    runtime: ImageUploadRuntime;
    projectId: string;
    getProjectId: () => string;
    storageSourceId?: string;
    retryNames?: string[] | null;
    beforeConfirmation?: (() => boolean | Promise<boolean>) | null;
    height?: number;
    onEvent?: (event: ImageUppyEvent) => void;
    onFallback?: (error: unknown) => void;
  }): Promise<{uppy: unknown; destroy: () => void}>;
}

declare module '*static/modules/material-upload-runtime.js' {
  export interface UploadProgress {
    loadedBytes: number;
    totalBytes: number;
    ratio: number;
  }
  export interface UploadChunkContext {
    chunkIndex: number;
    chunkNumber: number;
    chunkCount: number;
    chunkSize: number;
    totalFiles: number;
    onTransfer: (progress: UploadProgress) => void;
  }
  export interface UploadEvent extends UploadChunkContext {
    type: string;
    confirmedFiles: number;
    uploadedCount: number;
    failedCount: number;
    response?: {batch_id?: string; uploaded?: unknown[]; failed?: unknown[]};
  }
  export function partitionMaterialFiles(files: File[] | ArrayLike<File>, options?: {
    maxFiles?: number; maxBytes?: number;
  }): File[][];
  export const DEFAULT_UPLOAD_CHUNK_SIZE: number;
  export const DEFAULT_UPLOAD_CHUNK_BYTES: number;
  export function uploadMaterialFilesSequentially(files: File[], options: {
    requestChunk: (chunk: File[], context: UploadChunkContext) => Promise<unknown>;
    onEvent?: (event: UploadEvent) => void;
    projectUploaded?: (item: {id?: string; filename?: string}) => {id?: string; filename?: string};
    maxFiles?: number;
    maxBytes?: number;
  }): Promise<{
    totalFiles: number;
    confirmedFiles: number;
    uploaded: {id?: string; filename?: string}[];
    failed: {name?: string; filename?: string; reason?: string}[];
    batchIds: string[];
    chunks: number;
  }>;
  export function requestMaterialChunkRecoverable(files: File[], options: {
    projectId: string;
    datasetId?: string;
    storageSourceId?: string;
    requestId?: string;
    onTransfer?: (progress: UploadProgress) => void;
    xhrFactory?: () => XMLHttpRequest;
    fetchImpl?: typeof fetch;
    sleep?: (ms: number) => Promise<void>;
    pollMs?: number;
    maxPolls?: number;
  }): Promise<unknown>;
  export class MaterialUploadInterruptedError extends Error {
    details?: {confirmedFiles?: number; uploaded?: unknown[]; failed?: unknown[]};
  }
}

declare module '*static/modules/uppy-zip-adapter.js' {
  import type {ZipImportRuntime} from '*static/modules/zip-import-runtime.js';
  export interface ZipUploadFile {
    id: string;
    uploadId: string;
    name: string;
    size: number;
    phase: 'ready'|'waiting'|'uploading'|'pausing'|'paused'|'processing'|'handed-off'|'failed';
    progress: number|null;
    error: string;
  }
  export interface ZipUploadControls {
    add(files: FileList): void;
    upload(): Promise<unknown>;
    remove(id: string): void;
    togglePause(id: string): void;
    retry(id: string): Promise<unknown>;
  }

  export function mountUppyZipAdapter(options: {
    target: HTMLElement;
    runtime: ZipImportRuntime;
    projectId: string;
    loadUppy?: (target: HTMLElement) => Promise<unknown>;
    loadTimeoutMs?: number;
    onFallback?: (error?: unknown) => void;
    notify?: (message: string) => void;
    onViewChange?: (files: ZipUploadFile[]) => void;
  }): Promise<{uppy: unknown; controls?: ZipUploadControls; destroy: () => void}>;
}

declare module '*static/modules/zip-import-runtime.js' {
  export interface ZipImportSnapshotJob {
    impact_recovery_sequence?:number;
    id: string;
    batch_id?: string;
    file_name?: string;
    status?: string;
    stage?: string;
    message?: string;
    progress?: number | null;
    zip_display_progress?: {overall_progress?: number | null};
    queue_position?: number | null;
    report?: {imported_images?: number; annotated_images?: number; failed?: number};
    error?: string;
    created_at?: string;
    updated_at?: string;
    upload_id?: string;
    verificationReason?: string;
  }
  export function zipDisplayProgress(job: ZipImportSnapshotJob): ZipImportSnapshotJob['zip_display_progress'] | null;
  export interface ZipReviewPurpose {purpose:string;category_id?:string}
  export interface ZipImagePurpose {purpose:'positive'|'negative'|'unclassified'|'exclude';category_id:string}
  export interface ZipReviewGroup {group_id:string;state:string;image_count:number;example_path?:string}
  export interface ZipReviewFolder {folder_key:string;folder_path:string;annotated_count:number;suggested_usage?:string;annotation_groups?:ZipReviewGroup[]}
  export interface ZipReviewSnapshot {
    scanDigest:string;
    draftError:string;
    rows:{classId:string;name:string;boxCount:number;imageCount:number}[];
    mapping:Record<string,string>;pendingCreate:Record<string,string>;
    labels:{code:string;display_name?:string}[];
    modern:boolean;folderRequired:boolean;
    folders:{rows:ZipReviewFolder[];offset:number;next:number|null;total:number|null;error:string}|null;
    rules:Record<string,{usage_intent:string;sample_type:string;intended_label_codes:string[];negative_category_ids:string[]}>;
    classPurposes:Record<string,ZipReviewPurpose>;groupPurposes:Record<string,ZipReviewPurpose>;
    imagePurposes:Record<string,ZipImagePurpose>;
    categories:{id:string;name:string}[];
    sampleRequired:boolean;sample:{kind:string;labels:string[];categories:string[]};
    imageCount:number|null;pending:boolean;conflict:boolean;
  }
  export interface ZipReviewSample {
    preview_url?:string;filename?:string;bbox?:ZipReviewBox;bboxes?:ZipReviewBox[];
  }
  export interface ZipReviewBox {x?:number;y?:number;w?:number;h?:number;cx?:number;cy?:number}
  export interface ZipImportRuntime {
    recoverImpact(job:ZipImportSnapshotJob):Promise<ZipImportSnapshotJob|null>;
    getProjectId(): string;
    uploadBatch(input: unknown): Promise<unknown>;
    subscribeTransfers(listener: (event: Record<string, unknown>) => void): () => void;
    // Sole durable/network status owner. The native page only reads this
    // in-memory snapshot and may explicitly ask for a reconcile.
    snapshot(): {jobs: ZipImportSnapshotJob[]; current?: ZipImportSnapshotJob | null; busy?: boolean};
    reconcile(reason?: string): Promise<unknown>;
      openTask(taskId: string, options?: {present?: boolean}): Promise<ZipImportSnapshotJob | null>;
    cancelJob(taskId: string, skipConfirm?: boolean): Promise<unknown>;
    reviewSnapshot(id:string): ZipReviewSnapshot|null;
    setZipImagePurpose(id:string,path:string,rule:ZipImagePurpose|null): void;
    readReviewSamples(id:string,classId:string): Promise<ZipReviewSample[]>;
    loadFolderPage(id:string,offset?:number): Promise<void>;
    loadZipCategories(): Promise<void>;
    setLabelMapping(id:string,classId:string,code:string): void;
    stageNewLabel(id:string,classId:string,code:string): void;
    useSourceLabel(id:string,classId:string): void;
    previewOriginalLabels(id:string): void;
    setZipPurpose(id:string,key:string,kind:'class'|'group',purpose:string): void;
    setZipPurposeCategory(id:string,key:string,kind:'class'|'group',category:string): void;
    createReviewCategory(id:string,key:string,kind:'class'|'group'|'sample',name:string): Promise<void>;
    setSampleKind(id:string,kind:string): void;
    toggleSampleChoice(id:string,kind:string,code:string,checked:boolean): void;
    changeFolder(id:string,key:string,field:string,value:string|string[]): void;
    confirmLabels(id:string,options?:{
      authorizeLabels?:(labels:{code:string;name:string}[])=>Promise<boolean>;
      previewOnly?:boolean;impactToken?:string;
    }): Promise<unknown>;
    pauseUpload(uploadId?: string): Promise<unknown>;
    resumeTransfer(file: File, uploadId: string): Promise<unknown>;
    resumeFromFile(input: HTMLInputElement, uploadId: string): Promise<unknown>;
    beforeModalClose(layer: HTMLElement): void;
    destroy(): void;
    [key: string]: unknown;
  }
  export function installZipImportRuntime(options: {
    getState?: () => Record<string, unknown>;
    projectId?: () => string;
    notify?: (message: string) => void;
    fetchImpl?: typeof fetch;
    pollMs?: number;
    onReview?: (job:ZipImportSnapshotJob)=>boolean;
    refreshLabels?: ()=>Promise<unknown>;
  }): ZipImportRuntime | null;
}

declare module '*static/modules/material-upload-session.js' {
  export interface UploadSessionRecord {
    projectId: string; owner: string; totalFiles: number; requestIds: string[]; batchIds: string[];
    status: string; failed: number; requestSeed: string; deferred: boolean;
    pendingDecision: number; confirmationState: string;
    createdAt: string; updatedAt: string; source: string; legacy: boolean; owned: boolean;
  }
  export function uploadSessionStorageKey(actorKey: string, projectId: string): string;
  export function uploadSessionLegacyKey(projectId: string): string;
  export function uploadIndexStorageKey(actorKey: string, projectId: string): string;
  export function uploadRequestIds(seed: string, chunkCount: number): string[];
  export function readOwnedUploadSession(options: {
    actorKey: string; projectId: string; storage?: Storage;
  }): {session: UploadSessionRecord | null; key: string; migrated: boolean; unowned?: UploadSessionRecord | null};
  export function isUploadSessionUnresolved(session: UploadSessionRecord | null): boolean;
  export function writeUploadSession(options: {
    actorKey: string; projectId: string; patch?: Partial<UploadSessionRecord>;
    storage?: Storage; protectCurrent?: boolean;
  }): {ok: boolean; session: UploadSessionRecord | null; indexed?: boolean};
  export function clearUploadSession(options: {
    actorKey: string; projectId: string; storage?: Storage;
  }): boolean;
  export function updateUploadIndex(options: {
    actorKey: string; projectId: string; id: string;
    patch?: Partial<UploadSessionRecord>; storage?: Storage;
  }): Promise<boolean>;
  export function withUploadIdentityLock<T>(options: {
    actorKey: string; projectId: string; wait?: boolean;
  }, work: () => Promise<T> | T): Promise<T>;
  export function isUploadSessionProtected(session: UploadSessionRecord | null): boolean;
  export function listUploadSessions(options: {
    actorKey: string; projectId: string; storage?: Storage;
  }): UploadSessionRecord[];
}

declare module '*static/modules/upload-confirmation.js' {
  export interface UploadConfirmationRuntime {
    open(value: {
      projectId: string; batchIds: string[]; totalFiles: number;
      failed?: {name?: string; reason?: string}[]; requestIds?: string[];
    }): Promise<boolean>;
    restoreForProject(projectId: string, options?: {autoOpen?: boolean; sessionId?: string}): Promise<boolean>;
    recordSession(value: Record<string, unknown>): Record<string, unknown> | null;
    mount(container?: HTMLElement): void;
    submit(decision: 'clean' | 'ready' | 'later' | 'smart'): Promise<boolean>;
    getSession(): Record<string, unknown> | null;
    destroy(): void;
  }
  export function installUploadConfirmationRuntime(options: {
    title?: string;
    showReceiptTotals?: () => boolean;
    getState: () => Record<string, unknown>;
    api: (url: string, options?: RequestInit) => Promise<unknown>;
    getContainer: () => HTMLElement | null;
    previewImage?: (image: unknown) => void;
    notify?: (message: string) => void;
    storage?: Storage;
    document?: Document;
    window?: Window;
  }): UploadConfirmationRuntime;
  export function uploadSessionKey(projectId: string): string;
  export function confirmationSessionKey(projectId: string, sessionId?: string): string;
}
