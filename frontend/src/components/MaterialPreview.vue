<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import {ZoomIn} from '@element-plus/icons-vue';
import type {MaterialRow,MaterialBox} from '../types/materials';
import {materialMediaUrl} from '../api/materials';
const props=withDefaults(defineProps<{image:MaterialRow;projectId:string;boxes?:MaterialBox[];full?:boolean;showBoxes?:boolean;framed?:boolean;passive?:boolean;workbench?:boolean;openable?:boolean;nativeSize?:boolean;pannable?:boolean;verifiedObjectUrl?:string;stagedFrame?:{taskId:string;frameIndex:number};zipScan?:{jobId:string;path:string;digest:string}}>(),{full:false,showBoxes:true,framed:false});
const emit=defineEmits<{open:[]}>();
const failed=ref(false),retry=ref(0),zoom=ref(1),natural=ref({width:0,height:0});
const originalSize=ref(false);
const surface=ref<HTMLElement>(),fullscreen=ref(false),fullscreenError=ref(false);
const fullscreenAvailable=typeof document!=='undefined'&&document.fullscreenEnabled;
let pan:{pointerId:number;x:number;y:number;left:number;top:number}|undefined;
function beginPan(event:PointerEvent){
  const viewport=event.currentTarget as HTMLElement;
  if(!props.pannable||!props.full||event.button!==0||!event.isPrimary||
    (event.target as Element)?.closest('button')||
    (viewport.scrollWidth<=viewport.clientWidth&&viewport.scrollHeight<=viewport.clientHeight))return;
  pan={pointerId:event.pointerId,x:event.clientX,y:event.clientY,left:viewport.scrollLeft,top:viewport.scrollTop};
  viewport.setPointerCapture(event.pointerId);
  event.preventDefault();
}
function movePan(event:PointerEvent){
  if(!pan||pan.pointerId!==event.pointerId)return;
  const viewport=event.currentTarget as HTMLElement;
  viewport.scrollLeft=pan.left+pan.x-event.clientX;
  viewport.scrollTop=pan.top+pan.y-event.clientY;
  event.preventDefault();
}
function stopPan(event:PointerEvent){
  if(pan?.pointerId===event.pointerId)pan=undefined;
}
async function toggleFullscreen(){
  fullscreenError.value=false;
  try{
    if(document.fullscreenElement===surface.value)await document.exitFullscreen();
    else await surface.value?.requestFullscreen();
  }catch{fullscreenError.value=true}
}
function syncFullscreen(){fullscreen.value=document.fullscreenElement===surface.value}
const url=computed(()=>{
  if(props.verifiedObjectUrl?.startsWith('blob:'))return props.verifiedObjectUrl;
  if(props.stagedFrame)return `/api/v33/projects/${encodeURIComponent(props.projectId)}/video-tasks/${encodeURIComponent(props.stagedFrame.taskId)}/staged-frames/${props.stagedFrame.frameIndex}/content${props.full?'':'?thumbnail=true'}`;
  if(props.zipScan){
    const {jobId,path,digest}=props.zipScan;
    if(!/^[0-9a-f]{64}$/.test(digest))return '';
    const query=new URLSearchParams({path,scan_digest:digest});
    return `/api/v19/projects/${encodeURIComponent(props.projectId)}/import/jobs/${encodeURIComponent(jobId)}/impact-image-content?${query}`;
  }
  const media=materialMediaUrl(props.full?props.image.content_url:props.image.thumbnail_url,props.projectId,props.image.id,props.full?'content':'thumbnail');
  if(!media||!props.full||!/^[0-9a-f]{64}$/i.test(props.image.content_sha256||''))return media;
  const parsed=new URL(media,'https://material.invalid');
  parsed.searchParams.set('expected_sha256',props.image.content_sha256!);
  return parsed.pathname+parsed.search;
});
const imageKey=computed(()=>JSON.stringify([props.projectId,props.image.id,props.image.content_sha256,url.value,retry.value]));
const decoded=ref('');
const ready=computed(()=>decoded.value===imageKey.value);
const mismatched=computed(()=>ready.value&&props.full&&!!props.image.width&&!!props.image.height
  &&(natural.value.width!==props.image.width||natural.value.height!==props.image.height));
const width=computed(()=>props.full&&natural.value.width?natural.value.width:Number(props.image.width)||0),height=computed(()=>props.full&&natural.value.height?natural.value.height:Number(props.image.height)||0);
const ratio=computed(()=>{
  const {width:w,height:h}=natural.value;
  return w&&h?w/h:width.value>0&&height.value>0?width.value/height.value:1;
});
const validBoxes=computed(()=>(props.boxes||[]).filter(b=>[b.x1,b.y1,b.x2,b.y2].every(Number.isFinite)&&b.x2>b.x1&&b.y2>b.y1));
watch(imageKey,()=>{failed.value=false;decoded.value='';natural.value={width:0,height:0};zoom.value=1;originalSize.value=false},{flush:'sync'});
async function loaded(event:Event){
  const img=event.target as HTMLImageElement;
  const key=img.dataset.identity;
  try{await img.decode()}catch{if(key===imageKey.value)failed.value=true;return}
  if(key!==imageKey.value||!img.naturalWidth||!img.naturalHeight)return;
  natural.value={width:img.naturalWidth,height:img.naturalHeight};
  decoded.value=key;
}
function imageFailed(event:Event){if((event.target as HTMLImageElement).dataset.identity===imageKey.value)failed.value=true}
</script>
<template>
 <div ref="surface" class="material-media" :class="{full,framed:framed&&!full,workbench:workbench&&full}"
   :style="{'--media-ratio':ratio}" @fullscreenchange="syncFullscreen">
  <div v-if="full" class="zoom-tools" aria-label="图片查看工具">
   <button type="button" aria-label="缩小图片" @click="originalSize=false;zoom=Math.max(.25,zoom/1.25)">−</button>
   <span>{{ originalSize?'1:1':Math.round(zoom*100)+'%' }}</span>
   <button type="button" aria-label="放大图片" @click="originalSize=false;zoom=Math.min(8,zoom*1.25)">+</button>
   <button type="button" @click="originalSize=false;zoom=1">适应</button>
   <button v-if="nativeSize&&ready" type="button" :aria-pressed="originalSize"
     @click="originalSize=true;zoom=1">原始尺寸</button>
   <button v-if="workbench&&fullscreenAvailable" type="button" class="fullscreen-button"
     @click="toggleFullscreen">{{fullscreen?'退出全屏':'全屏'}}</button>
  </div>
  <p v-if="fullscreenError" class="preview-status" role="status">当前浏览器无法打开全屏。</p>
  <div class="media-scroll" :class="{pannable:pannable&&full}" :aria-busy="!!url&&!failed&&!ready"
    :tabindex="workbench||pannable?0:undefined" :aria-label="workbench||pannable?'图片画布':undefined"
    @pointerdown="beginPan" @pointermove="movePan" @pointerup="stopPan" @pointercancel="stopPan" @lostpointercapture="stopPan">
   <div v-if="url&&!failed" class="media-world" :style="full?{'--media-zoom':zoom,'--media-original-width':originalSize?natural.width+'px':undefined}:undefined">
    <img :key="imageKey" :data-identity="imageKey" :src="url" :alt="image.filename" :loading="full?'eager':'lazy'" decoding="async" @load="loaded" @error="imageFailed">
    <svg v-if="ready&&!mismatched&&showBoxes&&width>0&&height>0" class="box-layer" :viewBox="`0 0 ${width} ${height}`" preserveAspectRatio="none" aria-label="标注框预览">
     <g v-for="(box,index) in validBoxes" :key="index">
      <rect :x="box.x1" :y="box.y1" :width="box.x2-box.x1" :height="box.y2-box.y1" vector-effect="non-scaling-stroke"/>
      <text v-if="full" :x="box.x1" :y="Math.max(14,box.y1-3)" :font-size="Math.max(12,width/60)">{{ box.label||'目标' }}</text>
     </g>
    </svg>
    <button v-if="openable&&ready" class="media-open-button" type="button" :aria-label="`预览 ${image.filename}`" @click="emit('open')">
      <span aria-hidden="true"><el-icon><ZoomIn/></el-icon></span>
    </button>
    <p v-if="full&&!ready" class="preview-status" role="status">正在加载原图</p>
    <p v-else-if="mismatched" class="preview-status" role="status">原图尺寸与标注记录不一致</p>
   </div>
   <div v-else class="media-failed">
    <span>{{ failed?'图片读取失败':'缩略图未提供' }}</span>
    <button v-if="url&&!passive" type="button" @click="failed=false;retry++">重试图片</button>
   </div>
  </div>
 </div>
</template>
<style scoped>
.media-scroll.pannable{cursor:grab;touch-action:none}
.media-scroll.pannable:active{cursor:grabbing}
.material-media{background:var(--ui-field-bg);border-radius:10px;overflow:hidden}.media-scroll{overflow:auto;max-height:65vh}.media-world{position:relative;line-height:0;margin:auto}.full .media-world{width:calc(var(--media-zoom,1)*min(100%,var(--media-fit-height,10000px)*var(--media-ratio,1)))}.media-world img{width:100%;height:auto;display:block}.material-media:not(.full) .media-world img{aspect-ratio:auto}.box-layer{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}.box-layer rect{fill:transparent;stroke:#16a34a;stroke-width:2}.box-layer text{fill:#14532d;stroke:white;stroke-width:2;paint-order:stroke}.media-failed{min-height:130px;display:grid;place-content:center;gap:12px;color:var(--workspace-muted)}.zoom-tools{display:flex;gap:10px;align-items:center;padding:8px;background:var(--ui-surface)}.zoom-tools button,.media-failed button{border:1px solid var(--ui-border);background:var(--ui-surface);border-radius:6px;padding:6px 12px;cursor:pointer}.full .media-scroll{min-height:180px}.preview-status{padding:10px;margin:0;font-size:13px;line-height:1.5;color:var(--workspace-muted)}
.material-media.framed { background: var(--ui-field-bg); }
.framed .media-scroll {
  display: grid;
  place-items: center;
  aspect-ratio: var(--media-frame, 4 / 3);
  container-type: size;
  overflow: hidden;
}
.framed .media-world { width: min(100cqi, calc(100cqb * var(--media-ratio))); }
.framed .media-failed { min-height: 0; padding: 6px; text-align: center; }
.media-open-button {
  position:absolute;inset:0;border:0;padding:0;background:transparent;cursor:zoom-in;color:var(--ui-text);
}
.media-open-button span {
  position:absolute;inset-block-end:6px;inset-inline-end:6px;display:grid;place-items:center;
  min-block-size:28px;min-inline-size:28px;border:1px solid var(--ui-border-soft);
  border-radius:var(--ui-radius-control);background:var(--ui-frost);box-shadow:var(--ui-shadow-panel);
}
.media-open-button:focus-visible { outline:2px solid var(--ui-focus);outline-offset:-2px; }
@media (hover:hover) {
  .media-open-button span { opacity:0;transition:opacity var(--ui-motion-fast) var(--ui-ease); }
  .media-open-button:is(:hover,:focus-visible) span { opacity:1; }
}
.material-media.workbench{background:#17212e;border:1px solid var(--ui-border);border-radius:var(--ui-radius-control)}
.workbench .zoom-tools{flex-wrap:wrap;gap:6px;padding:8px 10px;border-bottom:1px solid var(--ui-border-soft);color:var(--ui-text);background:var(--ui-surface)}
.workbench .zoom-tools button{color:inherit;background:var(--ui-surface);border-color:var(--ui-border);min-width:28px;min-height:28px;padding:3px 8px}
.workbench .zoom-tools button:is(:hover,[aria-pressed="true"]){background:var(--ui-primary-soft)}
.workbench :is(button,.media-scroll):focus-visible{outline:2px solid var(--ui-focus);outline-offset:-2px}
.workbench .zoom-tools span{min-width:42px;text-align:center;font-size:12px;font-variant-numeric:tabular-nums}
.workbench .fullscreen-button{margin-inline-start:auto}
.workbench .media-scroll{display:grid;align-items:safe center;container-type:size;height:var(--material-canvas-height,var(--mme-canvas-height,480px));max-height:none}
.workbench .media-world{width:var(--media-original-width,calc(var(--media-zoom,1) * min(100cqi, 100cqb * var(--media-ratio))))}
.workbench .preview-status,.workbench .media-failed{color:#e4eaf2}
.workbench .media-world .preview-status{position:absolute;inset:auto 0 0;background:#17212ee0}
.workbench :is(.media-failed,.preview-status) button{color:var(--ui-text)}
.workbench:fullscreen{border:none;border-radius:0;--material-canvas-height:calc(100dvh - 46px)}
</style>
