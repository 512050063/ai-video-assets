# 变更说明：全站分辨率兼容（页面内容层 + 控件层收尾）

> 本文档可直接作为 GitHub PR 描述或 commit 说明使用。
> 对应提交：`95cda6034ab4`（回归测试补齐）、`b9ee892f5dfb`（全站控件层盘点与修复）。
> 这是「全站分辨率兼容」三步走方案的最后收尾：第一步弹窗流式宽度、第二步字号图标 token、
> 第三步页面内容层弹性化已完成，本轮做全量回归测试并补齐控件层遗留问题。

## 一、问题背景

项目此前完成了全站分辨率兼容的三步改造：弹窗宽度 `min(Npx, 52vw)`、字号图标 `clamp()` token、
表格列宽弹性化与侧栏自动折叠。但存在两个疑虑：

1. 前几步是「点名一项改一项」，缺少系统性验证，不确定是否还有遗漏或改错；
2. 页面控件层（下拉框、日期/时间选择器、数字输入、颜色面板、表单标签等）从未做过全站盘点与实测。

因此本轮改为**先全站扫描、再按类型逐类实测**，一次性把问题找齐并修复，而不是等用户逐项点名。

## 二、改动概览

| 批次 | 提交 | 内容 |
| --- | --- | --- |
| 回归测试补齐 | `95cda6034ab4` | 60 组真实浏览器实测；补齐 8 处小数固定字号、small/large 按钮尺寸流式化 |
| 全站控件层 | `b9ee892f5dfb` | 38 类 EP 组件盘点；修复下拉框高度、日期/时间面板字号、1024×768 日期面板出界 |

## 三、测试方法与覆盖

使用 Playwright（复用 `frontend/node_modules/playwright`，服务主机上的 Chromium），
注入测试用 JWT 到 `localStorage`，在多个分辨率下遍历核心页面，逐页测量：
页面横向溢出、侧栏宽度、按钮/输入框高度、表格列宽、弹窗宽度、浮层位置与出界情况。

测试脚本（均在 `.workbuddy/patches/`，默认只读、不改业务数据）：

| 脚本 | 用途 |
| --- | --- |
| `responsive_check.mjs` | 6 档分辨率 × 10 页面 = 60 组，测布局溢出、侧栏、按钮、表格、弹窗 |
| `components_check.mjs` | 30 组，逐类点开下拉/日期/颜色/菜单浮层，测控件与浮层尺寸、出界 |
| `date_probe.mjs` / `date_probe2.mjs` | 日期面板专项：面板尺寸、翻转行为、内部字号 |
| `remaining_probe.mjs` | 补测隐藏控件：设置页「自动更新」标签内时间选择器、发布数据「手动导入」弹窗内日期控件 |

实测分辨率：1920×1080、1600×900、1440×900、1366×768、1280×720、1024×768。

## 四、实测发现与修复

### 4.1 回归测试发现的两处遗漏

| 问题 | 现象 | 修复 |
| --- | --- | --- |
| 小数固定字号漏改 | `style.css` 有 8 处 `font-size: 10.5/11.5/12.5px`，是第二步的漏网之鱼，小屏不缩 | 全部改为 `clamp()`，上限等于原值，1920 及以上零影响 |
| small/large 按钮高度写死 | EP 把 `.el-button--small/large` 的 `--el-button-size` 写死为 24/40px，之前加的组件尺寸 token 对按钮无效 | 新增 `--el-button-size-small/large` 流式 token 并在全局覆盖，排除圆形按钮 |

### 4.2 全站控件层发现的三个问题

| 问题 | 现象 | 修复 |
| --- | --- | --- |
| 下拉框高度不缩 | 输入框已随视口 30→26px，下拉框始终 32px，同行控件高低不齐 | `.el-select__wrapper` 的 `min-height` 接到 `--el-component-size` 系列（含 small/large），实测 32→28px |
| 日期/时间面板字号写死 | EP 的 `.el-date-table` / `.el-time-spinner__item` 硬编码 `12px`，不随全局 token 变化 | 全局覆盖为 `var(--fs-xs)`，实测 1920=12px、1366/1024=11px |
| 1024×768 日期面板出界 | datetime 面板高 424px，从页面中下部弹出时 `bottom=840 > 768`，且 popper 未自动翻转，下半部分看不到 | 窄屏（≤1100px）去掉日期单元格 td/cell 的 padding 累积（每行 14px × 6 行）、压缩行高与滚轮项，面板 424→348px，实测 `bottom=759` |

### 4.3 全站组件清单（共 38 类）

扫描全部 `.vue` 得到：button 92、icon 91、form-item 84、table-column 65、input 61、option 51、
**select 37**、dialog 30、tag 22、form 18、input-number 18、tooltip 16、card 16、dropdown 10、
image 9、table 9、empty 8、**date-picker 8**、tab 8、checkbox 7、switch 6、color-picker 4、
upload 2、progress 2、drawer 1、**time-picker 1**、breadcrumb 3、descriptions 1、alert 1 等。

## 五、实测数据（关键指标）

| 指标 | 1920 | 1440 | 1366 | 1024 |
| --- | --- | --- | --- | --- |
| 页面横向溢出 | 0 | 0 | 0 | 0 |
| 侧栏宽度 | 240px | 68px（自动折叠） | 68px | 68px |
| 弹窗宽度 | 760px | 749px | 710px | 532px |
| 表格首列（创意灵感） | 123px | 100px | 98px | 88px |
| 输入框高度 | 30px | 26px | 26px | 26px |
| 下拉框高度 | 32px | 28px | 28px | 28px |
| small 按钮高度 | 24px | 22px | 22px | 22px |
| 日期面板字号 | 12px | 11px | 11px | 11px |
| JS 报错 | 0（1 次偶发资源连接失败未复现） | 0 | 0 | 0 |

最终回归：页面横向溢出 0、浮层出界 0、弹窗出界 0。

## 六、改动文件

| 文件 | 改动内容 |
| --- | --- |
| `frontend/src/style.css` | 8 处小数固定字号改 `clamp()`；新增 `--el-button-size-small/large` 与 small/large 按钮覆盖；`.el-select__wrapper` 高度接组件尺寸 token；`.el-date-table` / `.el-time-spinner__item` 字号接 `--fs-xs`；`.el-picker-panel` 加 `max-width: calc(100vw - 24px)`；新增 ≤1100px 日期面板紧凑化媒体查询 |
| `frontend/dist/` | 由 `npm run build` 重新生成，入口 `index-s2ipF0gc.js`、样式 `index-Cz26kJQP.css` |
| `项目文档.md` | 新增第 22.6 章（回归测试与补齐）、第 22.7 章（全站控件层盘点与实测） |
| `.workbuddy/patches/*.mjs` | 5 个回归测试脚本（只读，便于以后复测） |

## 七、兼容性与已知限制

- 所有 `clamp()` 的上限等于原 px 值，1920 及以上大屏与改动前完全一致；只有小屏按视口平滑收缩。
- 项目自定义的 `.city-select`（scoped `min-height: 24px`）优先级更高，不受下拉框全局改动影响。
- **默认按钮保持 32px 不缩**：其高度由 EP 的 `padding: 8px 15px` 撑出，强行覆盖会破坏登录页自定义的 22px 按钮；实测小屏下视觉正常。
- 窄屏日期面板通过压缩 padding 解决出界，日期格子行高 24px，仍满足可点击尺寸。
- 服务监听 `0.0.0.0:8000`，本机与局域网 `http://192.168.100.26:8000` 健康检查 200，`no-store` 与 SPA fallback 正常。

## 八、部署与升级说明

- 前端源码改动后必须执行 `npm run build` 更新 `frontend/dist`，并**强制重启服务**（计划任务 Stop/Start 不会结束旧 uvicorn 进程，需执行 `restart-service.ps1`）。
- 服务由 Windows 计划任务「AI Video Assets Service」独立运行，不依赖 WorkBuddy 会话。
- 浏览器若仍显示旧样式，请 Ctrl+F5 强制刷新；`index.html` 已设 `no-store`。
- 复测可直接运行 `.workbuddy/patches/` 下的 `.mjs` 脚本（需先生成测试 token）。

## 建议提交信息

```
fix: 全站控件层盘点与多分辨率回归测试

- 扫描全站 38 类 Element Plus 组件，6 档分辨率逐类交互实测
- 下拉框 min-height 接组件尺寸 token，32→28px
- 日期/时间面板写死的 12px 字号接 --fs-xs，1366/1024 为 11px
- 窄屏压缩日期面板 padding 累积，424→348px，修复 1024x768 出界
- 补齐 8 处小数固定字号、small/large 按钮尺寸
- 页面溢出 0、浮层出界 0、弹窗出界 0
```
