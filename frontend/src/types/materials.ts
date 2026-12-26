import type {BrowseContext} from './model-browse';
export interface MaterialBox {label?:string;class_id?:string|number;x1:number;y1:number;x2:number;y2:number;confidence?:number|null}
export interface MaterialRow {id:string;filename:string;width?:number;height?:number;size_bytes?:number;storage_source_id?:string;source_batch_id?:string;import_batch_id?:string;storage_type?:string;source_type?:string;annotation_issue_type?:string;processing_status?:string;annotation_state?:string;quality_status?:string;source_available?:boolean;content_sha256?:string;created_at?:string;updated_at?:string;labels?:string[];annotation_preview?:MaterialBox[];box_count?:number;thumbnail_url?:string;content_url?:string;dataset_id?:string}
export type MaterialTab = 'all'|'positive'|'negative'|'unannotated'|'needs_review'|'annotated'|'unprocessed'|'processed';
export interface MaterialFilters {dataset_id?:string;query:string;label?:string;labels?:string[];annotation_state:string;sample_kind?:string;processing_status:string;quality_status:string;storage_source_id:string;source_batch_id:string;created_from:string;created_to:string}
export interface MaterialMemory {filters:MaterialFilters;page:number;layout:'grid'|'list';density?:'large'|'standard'|'compact';selectedItems:string[];detailId?:string;tab?:MaterialTab;filteredAll?:boolean;excludedItems?:string[];resultTotal?:number;selectionRevision?:number;explicitRevision?:number;restoredExplicit?:string[];recheckAnnotationReturn?:boolean}
export interface MaterialHistory {
  items:{task_id:string;algorithm_id?:string;algorithm_name?:string;version_id?:string;role?:string;status?:string;evidence?:number;finished_at?:string}[];
  page:number;page_size:number;total:number;coverage?:string|Record<string,unknown>;state?:string;
  current_algorithm_trained?:boolean;other_algorithm_trained?:boolean;
  summary?:{algorithm_ids?:string[];training_task_count?:number;possible_training_task_count?:number};
}
export interface MaterialContext extends Pick<BrowseContext,'projectId'|'get'|'signal'> { actorKey?:string;projectName?:string;memory:BrowseContext['memory']&{materials?:MaterialMemory};renameMaterial?(id:string,name:string):Promise<string>;openMaterials?():void;openImports?():void;openNativeUpload?(source?:string):void;openNativeZip?():void;openUploadTasks?():void;openNegativePool?():void;legacyMaterials?(action?:'manage'|'upload'|'annotate',id?:string):void;history?(id:string,page:number,signal:AbortSignal,algorithmId?:string):Promise<MaterialHistory>}
export interface MaterialPage {ok:boolean;project_id:string;items:MaterialRow[];total:number;page:number;page_size:number;total_pages:number;has_next:boolean;repository_revision?:number}
export interface MaterialDetail {ok:boolean;project_id:string;image:MaterialRow;annotation:{boxes:MaterialBox[];annotation_state:string;annotation_version?:number;updated_at?:string;reviewed_label_codes?:string[];source_content_sha256?:string};boxes_total:number;boxes_truncated:boolean}
