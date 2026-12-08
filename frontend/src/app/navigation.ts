import {DataAnalysis, Aim, Grid, VideoPlay, Picture, Film, MagicStick, CollectionTag,
  Monitor, Connection, Setting, Coin, Link, Files, Sort, ArrowDown, ArrowUp, ArrowLeft, ArrowRight, SetUp}
  from '@element-plus/icons-vue';

// Keep the product menu order and the existing legacy destination identifiers.
export const menus=[
  {name:'总览',pages:[['总览','总览'],['质量中心','质量中心']]},
  {name:'算法生成',pages:[['算法库','算法列表'],['训练任务','训练任务']]},
  {name:'数据中心',pages:[['素材库','数据集'],['视频切帧','视频切帧'],['自动标注及清洗','自动标注及清洗'],['标签管理','标签管理']]},
  {name:'高级功能',pages:[['算力与节点','服务节点'],['模型转换环境','部署资源'],['训练策略','训练策略'],['AI 辅助配置','模型配置'],['存储管理','存储配置']]},
  {name:'系统与对接',pages:[['平台对接','平台对接'],['畅联云数据','畅联云数据'],['历史数据迁移中心','历史数据迁移中心']]},
];
export const menuIcons = {
  '总览':DataAnalysis,'质量中心':Aim,'算法列表':Grid,'训练任务':VideoPlay,'数据集':Picture,
  '视频切帧':Film,'自动标注及清洗':MagicStick,'标签管理':CollectionTag,'服务节点':Monitor,
  '部署资源':Connection,'模型配置':Setting,'存储配置':Coin,'平台对接':Link,'训练策略':SetUp,
  '畅联云数据':Files,'历史数据迁移中心':Sort,'AI算法底座':Grid,
  expand:ArrowDown, fold:ArrowUp, collapse:ArrowLeft, restore:ArrowRight,
};
export function legacyUrl(projectId:string,page:string,algorithmId='',versionId='',action=''){
  return '/?'+new URLSearchParams({spa_handoff:'1',project_id:projectId,page,algorithm_id:algorithmId,version_id:versionId,action});
}
