<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue';
import type {init} from './echarts';
const props=defineProps<{scores:Record<string,number|null>}>();
const rows=computed(()=>Object.entries(props.scores).map(([label,value])=>{
 const valid=typeof value==='number'&&Number.isFinite(value);
 return {label,value:valid?Math.max(0,Math.min(100,value)):null};
}));
const described=computed(()=>rows.value.map(row=>`${row.label} ${row.value===null?'未提供':row.value.toFixed(1)}`).join('，'));
const host=ref<HTMLElement>();
let chart:ReturnType<typeof init>|undefined,observer:ResizeObserver|undefined,active=true;
function draw(){
  if(!chart)return;
  const current=rows.value;
  chart?.setOption({
    animation:false,
    grid:{left:10,right:48,top:10,bottom:26,containLabel:true},
    xAxis:{type:'value',min:0,max:100,interval:20,axisLabel:{formatter:(value:number)=>String(value)}},
    yAxis:{type:'category',inverse:true,data:current.map(row=>row.value===null?`${row.label}（未提供）`:row.label),
      axisLabel:{width:112,overflow:'break',lineHeight:16}},
    series:[{name:'维度评分（0–100）',type:'bar',barMaxWidth:18,data:current.map(row=>row.value),itemStyle:{color:'#3f4650'},
      label:{show:true,position:'right',distance:6,color:'#111827',fontSize:12,formatter:(params:{value?:unknown})=>typeof params.value==='number'?params.value.toFixed(1):''}}]
  });
}
onMounted(async()=>{
  const {init}=await import('./echarts');
  if(!active||!host.value)return;
  chart=init(host.value);draw();
  observer=new ResizeObserver(()=>chart?.resize());observer.observe(host.value);
});
watch(()=>props.scores,draw,{deep:true});
onUnmounted(()=>{active=false;observer?.disconnect();chart?.dispose()});
</script>

<template>
  <div ref="host" class="scores" role="img" :aria-label="described" :data-chart-values="JSON.stringify(rows)"/>
</template>

<style scoped>
.scores{width:100%;height:220px}
</style>
