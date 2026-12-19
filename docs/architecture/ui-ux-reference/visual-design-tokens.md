# 畅联云视觉变量

项目唯一正式设计规范见 [设计系统主规范](../design-system/MASTER.md)；Token 以 `frontend/src/styles/workspace-tokens.css` 为唯一变量源，交互与共享控件实现见 `workspace-controls.css`。主色 `#315BE8`、正文 `#182230`、背景 `#F4F6FA`，素材筛选、搜索、卡片、弹窗与全局导航均继承该主题。本批素材筛选使用 `--ui-action-secondary`、`--ui-text`、`--ui-font-small` 和 4/8px 间距变量。

Linear 和 shadcn/ui 的中性色空间提供密度参考；平台使用统一正式主题主色、品牌和数据语义。技术正文可读，统计值和普通元数据采用不同字重，默认边界克制，选择与焦点清楚。弹层只在遮挡正文时抬高层级。参考截图 `linear.png`、`shadcn-sidebar.png`、`saasui.png`。[Linear](https://linear.app/) · [shadcn/ui Blocks](https://ui.shadcn.com/blocks) · [SaaSUI B2B 示例](https://www.saasui.design/b2b-saas-ui-design)
