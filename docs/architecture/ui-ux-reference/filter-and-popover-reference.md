# 筛选、气泡与应用状态

Semi 多选的候选与选中状态分开，标签提供轻量反馈。Popover 可承载可交互内容，Tooltip 适合指标说明。菜单项操作交给带焦点和回焦的 Dropdown。Linear 在结果附近呈现当前筛选。参考截图 `semi-select-multiple.png`、`semi-popover.png`、`semi-dropdown.png`、`linear-filters.png`。[Semi Select](https://semi.design/zh-CN/input/select) · [Semi Popover](https://semi.design/zh-CN/show/popover) · [Linear Filters](https://linear.app/docs/filters)

素材库在结果上方显示已应用筛选，并允许用户单独撤销。撤销使用已经生效的筛选构建请求，保留其余已应用字段，从第一页使用原 v61 接口重新读取。服务端筛选变更时仍走既有的筛选全集复位与读请求取消。键盘移除后焦点回到搜索框。公共负样本池的分类选择继续遵从原类别有效性、确认和正式回执。
