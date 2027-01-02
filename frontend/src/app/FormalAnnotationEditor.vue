<script setup lang="ts">
import {ElMessageBox} from 'element-plus';
import {computed,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue';
import AnnotationEditor from '../components/AnnotationEditor.vue';
import type {AiEditorBox,AiEditorContext,AiEditorSnapshot} from '../types/ai-editor';
import type {ReviewLabel} from '../api/ai-review';
import {readFormalAnnotation,sameFormalBoxes,writeFormalAnnotation,type FormalPayload} from '../api/formal-annotation';
import {createAnnotoriousEditor} from '../../../static/modules/annotorious-editor.js';
import {withLegacyBoxIdentities} from '../../../static/modules/annotation-geometry-adapter.js';
import {annotationSavePayload} from '../../../static/modules/annotation-workbench.js';
import {browseError} from '../api/model-browse';
import {useWorkspace} from './main';

const props=defineProps<{projectId:string;imageId:string;labels:ReviewLabel[];hasNext:boolean}>();
const emit=defineEmits<{back:[];navigate:[delta:number];settled:[imageId:string,advance:boolean,cleared:boolean]}>();
const controller=new AbortController();
const workspace=useWorkspace(),actorKey=workspace.actorKey;
const draftKey=actorKey?'formal-annotation-draft:'+JSON.stringify([actorKey,props.projectId,props.imageId]):'';
const row=shallowRef<Awaited<ReturnType<typeof readFormalAnnotation>>>();
const boxes=shallowRef<AiEditorBox[]>([]),baseline=shallowRef<AiEditorBox[]>([]);
const busy=ref(false),saving=ref(false),error=ref(''),notice=ref(''),conflict=ref(false),epoch=ref(0);
type PendingSave={payload:FormalPayload;scope:string[];advance:boolean;automatic?:boolean};
type LocalDraft={sha:string;version:number;boxes:AiEditorBox[];reviewed:string[];pending?:PendingSave};
const pending=shallowRef<PendingSave>();
let inFlight:PendingSave|undefined;
let autoSaveTimer:number|undefined;
let savePromise:Promise<void>|null=null;
const draftMessage=ref('');
const active=ref<string|null>(null),selectedLabel=ref(props.labels[0]?.code||''),filter=ref(''),reviewed=ref<string[]>([]);
const view=ref({mode:'draw',visible:true,scale:1});
const dirty=computed(()=>JSON.stringify(boxes.value)!==JSON.stringify(baseline.value)||reviewed.value.length>0);
const usable=computed(()=>!!row.value&&row.value.image.source_available!==false&&/^[0-9a-f]{64}$/.test(row.value.image.content_sha256||''));
const sameActor=computed(()=>!!actorKey&&workspace.actorKey===actorKey);
const locked=computed(()=>!sameActor.value||busy.value||saving.value||!!pending.value||conflict.value||!usable.value);
const shortcuts=computed(()=>{
  const keys=new Map<string,ReviewLabel>();
  for(const label of props.labels)if(/^[1-9]$/.test(label.hotkey||'')&&!keys.has(label.hotkey!))keys.set(label.hotkey!,label);
  props.labels.slice(0,9).forEach((label,index)=>{
    const key=String(index+1);
    if(!label.hotkey&&!keys.has(key))keys.set(key,label);
  });
  return keys;
});
const history:AiEditorBox[][]=[],redo:AiEditorBox[][]=[];
type Kernel=Awaited<ReturnType<typeof createAnnotoriousEditor>>;
let kernel:Kernel|undefined,mountController:AbortController|undefined,geometryError=false;
const label=()=>props.labels.find(item=>item.code===selectedLabel.value)||null;
function sync(){kernel?.sync({label:label(),locked:locked.value})}
function apply(value:NonNullable<typeof row.value>, preserveHistory=false){
  clearAutoSave();
  row.value=value;
  baseline.value=withLegacyBoxIdentities(value.annotation.boxes,{imageId:props.imageId});
  boxes.value=baseline.value;
  if(!preserveHistory)history.length=redo.length=0;
  active.value=null;
  reviewed.value=[];
}
function setBoxes(next:AiEditorBox[]){
  if(locked.value||JSON.stringify(next)===JSON.stringify(boxes.value))return;
  history.push(boxes.value);
  if(history.length>50)history.shift();
  redo.length=0;
  boxes.value=next;
  scheduleAutoSave();
}
function clearAutoSave(){
  if(autoSaveTimer!==undefined){window.clearTimeout(autoSaveTimer);autoSaveTimer=undefined}
}
function scheduleAutoSave(){
  clearAutoSave();
  if(!dirty.value||locked.value||conflict.value||!usable.value||!sameActor.value)return;
  autoSaveTimer=window.setTimeout(()=>{
    autoSaveTimer=undefined;
    if(!locked.value&&dirty.value)void save(false,false,true);
  },900);
}
function undo(){
  if(locked.value)return;
  kernel?.flush();
  const previous=history.pop();
  if(previous){redo.push(boxes.value);boxes.value=previous;active.value=null;sync();scheduleAutoSave()}
}
function redoEdit(){
  if(locked.value)return;
  const next=redo.pop();
  if(next){history.push(boxes.value);boxes.value=next;active.value=null;sync();scheduleAutoSave()}
}
async function clearCurrentBoxes(){
  if(locked.value||!boxes.value.length)return;
  try{
    await ElMessageBox.confirm('清空当前图片的全部框后，图片恢复为待标注。', '清空标注框', {
      type:'warning',confirmButtonText:'清空标注框',cancelButtonText:'取消',
    });
  }catch{return}
  if(locked.value||controller.signal.aborted)return;
  kernel?.flush();
  setBoxes([]);
  active.value=null;
  reviewed.value=[];
  sync();
}
const canRestorePending=computed(()=>!boxes.value.length&&
  ['confirmed_empty','partial'].includes(String(row.value?.annotation.annotation_state||'')));
async function restorePending(){
  if(locked.value||!canRestorePending.value)return;
  try{
    await ElMessageBox.confirm('恢复后，这张图片需要重新标注或重新确认无目标。','恢复待标注',{
      type:'warning',confirmButtonText:'恢复待标注',cancelButtonText:'取消',
    });
  }catch{return}
  if(!canRestorePending.value||controller.signal.aborted)return;
  await save(false,false,false,true);
}
function select(index:number){
  const id=boxes.value[index]?.id;
  return id!=null&&kernel?.select(id);
}
function chooseLabel(code:string){selectedLabel.value=code;sync()}
function mayLeave(){
  if(saving.value)return false;
  kernel?.flush();
  return !(dirty.value||pending.value)||confirm('当前标注有未保存或待核对的修改。确定离开？');
}
async function settleForLeave(){
  if(savePromise)await savePromise;
  kernel?.flush();
  if(!dirty.value)return !pending.value&&!conflict.value||confirm('当前标注有待核对或并发修改。确定离开？');
  if(!locked.value&&usable.value&&sameActor.value&&!pending.value&&!conflict.value){
    await save();
    if(!dirty.value&&!pending.value&&!conflict.value)return true;
  }
  return mayLeave();
}
function rememberDraft(){
  const current=row.value;
  if(!sameActor.value||!draftKey||!current)return false;
  try{
    const packet=inFlight||pending.value;
    if(!dirty.value&&!packet){sessionStorage.removeItem(draftKey);return true}
    const draft:LocalDraft={sha:current.image.content_sha256,
      version:packet?.payload.expected_version??current.annotation.version,
      boxes:packet?.payload.boxes??boxes.value,reviewed:reviewed.value,pending:packet};
    sessionStorage.setItem(draftKey,JSON.stringify(draft));
    return true;
  }catch{draftMessage.value='浏览器无法保留草稿或待核对请求。';return false}
}
function restoreDraft(current:NonNullable<typeof row.value>){
  if(!sameActor.value||!draftKey)return;
  try{
    const draft=JSON.parse(sessionStorage.getItem(draftKey)||'null') as LocalDraft|null;
    if(!draft)return;
    if(draft.sha!==current.image.content_sha256||!Array.isArray(draft.boxes)||!Array.isArray(draft.reviewed)){
      draftMessage.value='原图已变化或草稿不可读取，请以当前正式标注为准。';return;
    }
    const packet=draft.pending;
    if(packet&&packet.payload.expected_version===draft.version&&packet.payload.source_content_sha256===draft.sha){
      pending.value=packet;
      if(draft.version===current.annotation.version)boxes.value=draft.boxes;
      reviewed.value=draft.reviewed.filter(code=>props.labels.some(item=>item.code===code));
      draftMessage.value='已恢复待核对请求，请确认原保存结果。';return;
    }
    if(draft.version!==current.annotation.version){
      draftMessage.value='正式版本已更新。旧草稿未应用，请核对当前标注。';return;
    }
    if(draft.boxes.some(box=>!props.labels.some(item=>item.code===box.label&&(box.class_id==null||String(item.class_id)===String(box.class_id))))){
      draftMessage.value='标签已变更。旧草稿未应用，请核对当前正式标注。';return;
    }
    boxes.value=draft.boxes;
    reviewed.value=draft.reviewed.filter(code=>props.labels.some(item=>item.code===code));
    draftMessage.value='已恢复此标签页的未保存草稿。';
  }catch{draftMessage.value='浏览器草稿无法读取。'}
}
watch([boxes,reviewed,pending],rememberDraft);
async function load(restore=false){
  if(saving.value||busy.value)return;
  busy.value=true;error.value='';sync();
  try{
    const fresh=await readFormalAnnotation(props.projectId,props.imageId,controller.signal);
    if(controller.signal.aborted)return;
    apply(fresh);pending.value=undefined;conflict.value=false;geometryError=false;notice.value='';draftMessage.value='';epoch.value++;
    if(restore)restoreDraft(fresh);
  }catch(cause){if(!controller.signal.aborted)error.value=browseError(cause)}
  finally{busy.value=false;sync()}
}
async function verify(){
  const packet=pending.value;
  if(!sameActor.value||!packet||busy.value||saving.value)return;
  busy.value=true;error.value='';
  try{
    const fresh=await readFormalAnnotation(props.projectId,props.imageId,controller.signal);
    if(controller.signal.aborted)return;
    const {annotation,image}=fresh;
    if(image.content_sha256!==packet.payload.source_content_sha256){
      conflict.value=true;throw new Error('原图代际已变化，请重新载入核对');
    }
    if(annotation.version===packet.payload.expected_version){
      notice.value='尚未读到原保存回执。请稍后再核对，或放弃待核修改。';
      draftMessage.value='';
      return;
    }
    const scope=[...new Set(annotation.annotation_scope||[])].sort();
    if(annotation.version!==packet.payload.expected_version+1||annotation.annotation_state!==packet.payload.annotation_state
      ||JSON.stringify(scope)!==JSON.stringify(packet.scope)||!sameFormalBoxes(annotation.boxes,packet.payload.boxes)){
      conflict.value=true;throw new Error('服务端标注已变化。当前修改仍保留，请重新载入核对');
    }
    const cleared=packet.payload.annotation_state==='unannotated'&&
      (baseline.value.length>0||canRestorePending.value);
    apply(fresh,true);pending.value=undefined;draftMessage.value='';notice.value=packet.automatic?'已自动保存正式标注':'已核对当前正式标注';
    emit('settled',props.imageId,packet.advance,cleared);
  }catch(cause){if(!controller.signal.aborted)error.value=browseError(cause)}
  finally{busy.value=false;sync()}
}
function save(confirmReview=false,advance=false,automatic=false,resetReview=false):Promise<void>{
  if(savePromise)return savePromise;
  const run=runSave(confirmReview,advance,automatic,resetReview);
  savePromise=run;
  const clear=()=>{if(savePromise===run)savePromise=null};
  void run.then(clear,clear);
  return run;
}
async function runSave(confirmReview=false,advance=false,automatic=false,resetReview=false){
  const current=row.value;
  if(!kernel||!current||locked.value)return;
  clearAutoSave();
  error.value='';
  kernel.flush();
  clearAutoSave();
  if(geometryError){error.value='框坐标转换有误，请重新载入核对后保存。';return}
  if(resetReview&&!canRestorePending.value)return;
  if(!confirmReview&&!resetReview&&JSON.stringify(boxes.value)===JSON.stringify(baseline.value)){
    if(advance)emit('navigate',1);
    return;
  }
  if(confirmReview&&!reviewed.value.length){error.value='请选择本次确实已核对的标签';return}
  const payload=annotationSavePayload({annotation:current.annotation,image:current.image,boxes:boxes.value,
    reviewedLabelCodes:confirmReview?reviewed.value:[],confirmEmpty:confirmReview});
  const prior=payload.annotation_state==='annotated'?current.annotation.annotation_scope||[]:[];
  const scope=[...new Set([...prior,...payload.reviewed_label_codes])].sort();
  inFlight={payload,scope,advance,automatic};
  if(!rememberDraft()){
    inFlight=undefined;
    error.value='无法记录待核对请求，未提交正式标注。';
    return;
  }
  saving.value=true;sync();
  try{
    await writeFormalAnnotation(props.projectId,props.imageId,payload);
    if(controller.signal.aborted)return;
    pending.value=inFlight;
    inFlight=undefined;
  }catch(cause){
    if(controller.signal.aborted)return;
    const status=(cause as {httpStatus?:number}).httpStatus;
    if(status===409){conflict.value=true;error.value=browseError(cause)}
    else if(status&&[400,401,403,404,422].includes(status))error.value=browseError(cause);
    else{pending.value=inFlight;error.value='保存结果待核对，请读取当前正式标注。'}
  }finally{inFlight=undefined;if(!controller.signal.aborted)rememberDraft();saving.value=false;sync()}
  if(pending.value&&!error.value&&!controller.signal.aborted)await verify();
}
const context:AiEditorContext={
  async mount(refs){
    const image=row.value?.image;
    if(image?.width!==refs.image.naturalWidth||image.height!==refs.image.naturalHeight)
      throw new Error('原图尺寸和当前正式记录不一致');
    mountController?.abort();
    const signal=(mountController=new AbortController()).signal;
    const editor=await createAnnotoriousEditor({...refs,signal,getBoxes:()=>boxes.value,getLabels:()=>props.labels,getLabel:label,
      isActive:()=>!controller.signal.aborted,onCommit:setBoxes,onSelect:id=>{active.value=id},
      onSave:()=>void save(),onNavigate:delta=>emit('navigate',delta),onUndo:undo,onRedo:redoEdit,
      onChooseLabel:item=>chooseLabel(item.code),onError:cause=>{geometryError=true;error.value=browseError(cause)},
      shortcutLabel:key=>shortcuts.value.get(key),
      onViewportChange:({scale})=>{view.value.scale=scale},onModeChange:mode=>{view.value.mode=mode},
      onVisibilityChange:visible=>{view.value.visible=visible},
    });
    if(signal.aborted||controller.signal.aborted){editor.destroy();return}
    kernel=editor;view.value={...editor.snapshot()};sync();return editor;
  },
  release(handle){
    if(handle&&handle!==kernel){(handle as Kernel).destroy();return}
    mountController?.abort();kernel?.destroy();kernel=undefined;
  },
  actions:{
    mode:value=>kernel?.setMode(value),label:chooseLabel,select,
    reclass:(index,code)=>{if(select(index))kernel?.reclassSelected(code)},
    remove:index=>{if(select(index))kernel?.deleteSelected()},
    undo,redo:redoEdit,visibility:()=>kernel?.setVisibility(!view.value.visible),
    filter:code=>{filter.value=code;kernel?.setClassFilter(code?[code]:null)},
    zoom:delta=>kernel?.zoom(delta),fit:()=>kernel?.fit(),resetZoom:()=>kernel?.resetZoom(),
    save:()=>save(),reload:()=>{if(mayLeave())void load()},cancel:()=>emit('back'),
  },
};
const snapshot=computed<AiEditorSnapshot|undefined>(()=>{
  const current=row.value;if(!current)return;
  const image=current.image,index=boxes.value.findIndex(box=>String(box.id)===active.value);
  return {imageId:props.imageId,filename:(image.filename||props.imageId).replaceAll('\\','/').split('/').at(-1)||props.imageId,
    url:`/api/v61/projects/${encodeURIComponent(props.projectId)}/materials/${encodeURIComponent(props.imageId)}/content?expected_sha256=${encodeURIComponent(image.content_sha256||'')}`,
    width:image.width||0,height:image.height||0,boxes:boxes.value,
    labels:props.labels.map(item=>({...item,shortcut:[...shortcuts.value].find(([,label])=>label.code===item.code)?.[0]})),activeBox:index<0?null:index,
    labelCode:selectedLabel.value,filterCode:filter.value,dirty:dirty.value,saving:saving.value,
    pending:locked.value,view:view.value,revision:current.annotation.version};
});
const states:Record<string,string>={annotated:'已标注',unannotated:'待标注',confirmed_empty:'已确认无目标',partial:'部分已复核',needs_review:'待审核'};
function beforeUnload(event:BeforeUnloadEvent){
  kernel?.flush();
  rememberDraft();
  if(dirty.value||saving.value||pending.value){event.preventDefault();event.returnValue=''}
}
onMounted(()=>{window.addEventListener('beforeunload',beforeUnload);void load(true)});
onBeforeUnmount(()=>{clearAutoSave();window.removeEventListener('beforeunload',beforeUnload);controller.abort();context.release()});
defineExpose({mayLeave,settleForLeave});
</script>

<template>
  <AnnotationEditor v-if="snapshot" :key="epoch" :context="context" :snapshot="snapshot" native formal>
    <template #footer="{ready}">
      <div class="formal-review">
        <strong>{{ states[row?.image.annotation_state||row?.annotation.annotation_state||'']||'状态待核对' }}</strong>
        <small>已确认范围：{{ row?.annotation.annotation_scope?.join('、')||'无' }}</small>
        <small v-if="!usable">缺少可验证的原图身份，当前只读。</small>
        <small v-else-if="saving" role="status">正在保存…</small>
        <small v-else-if="dirty" class="formal-unsaved">有未保存修改</small>
        <small v-if="dirty&&!saving&&!conflict&&!pending&&!error" class="formal-autosave">停止编辑约 1 秒后自动保存</small>
        <small v-if="draftMessage" role="status">{{draftMessage}}</small>
        <span v-if="conflict" class="formal-unsaved">已检测到并发修改，请重新载入后核对。</span><span v-if="error" role="alert">{{ error }}</span><span v-else-if="notice" role="status">{{ notice }}</span>
      </div>
      <div class="formal-save">
        <el-select v-model="reviewed" multiple filterable collapse-tags placeholder="选择实际核对的标签"
          aria-label="已核对标签" :teleported="false" :disabled="locked||!ready">
          <el-option v-for="item in labels" :key="item.code" :label="item.display_name||item.code" :value="item.code"/>
        </el-select>
        <el-button v-if="pending&&!conflict" :loading="busy" @click="verify">核对保存结果</el-button>
        <el-button v-if="pending&&!conflict&&notice" :disabled="busy" @click="context.actions.reload()">放弃待核修改</el-button>
        <el-button v-if="dirty&&!pending&&!error&&!conflict" :disabled="locked" @click="context.actions.reload()">放弃草稿</el-button>
        <el-button v-if="conflict||error" :disabled="saving||busy" @click="context.actions.reload()">重新载入</el-button>
        <el-button v-if="snapshot.boxes.length" :disabled="locked||!ready" type="danger" plain @click="clearCurrentBoxes">清空标注框</el-button>
        <el-button v-if="canRestorePending" :disabled="locked||!ready" type="warning" plain @click="restorePending">恢复待标注</el-button>
        <el-button :disabled="locked||!ready" @click="save()">保存标注</el-button>
        <el-button v-if="hasNext" :disabled="locked||!ready" @click="save(false,true)">保存并继续</el-button>
        <el-button type="primary" :disabled="locked||!ready||!reviewed.length" :loading="saving" @click="save(true)">
          {{ snapshot.boxes.length?'保存并确认审核':'确认所选类别无目标' }}
        </el-button>
      </div>
    </template>
  </AnnotationEditor>
  <section v-else class="opening">
    <p v-if="error" role="alert">{{ error }}</p><p v-else role="status">正在读取正式标注…</p>
    <el-button v-if="error" :disabled="busy" @click="load(true)">重试读取</el-button>
  </section>
</template>

<style scoped>
.opening{padding:24px}.formal-review{display:flex;flex-direction:column;gap:3px}.formal-unsaved{color:var(--el-color-warning-dark-2,#854d0e);font-weight:600}.formal-save{display:flex;gap:6px;flex-wrap:wrap}.formal-save .el-select{width:200px}
.formal-autosave{color:var(--ui-text-secondary);font-size:12px}
.formal-save :deep(.el-button){margin:0}.formal-review span{max-width:460px;overflow-wrap:anywhere}
</style>
