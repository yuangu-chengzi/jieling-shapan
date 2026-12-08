# web/ — Vue 3 沙盘工作台

**职责**：调解员界面。案子列表、方案编辑、推演面板、分叉实验、敏感度扫描、解铃助手；构建成静态文件，由 Java 一起 serve。

| 入口 | 负责什么 |
|---|---|
| `src/views/CaseWorkbench.vue` | 工作台：三步进度、案情、当事人、方案、预演区 |
| `src/components/NegotiationPanel.vue` | 对话、流式气泡、内部状态、拦停卡片、推荐方案 |
| `src/components/ForkCompare.vue` | 分叉实验 A/B 对比 |
| `src/components/SensitivityDialog.vue` | 敏感度扫描输入与结果表 |
| `src/components/AssistantPanel.vue` | 解铃助手抽屉（问法条、术语、下一步） |
| `src/api.js` | 前端 API 契约（字段一律 snake_case） |
| `src/jobPoll.js` | 后台任务轮询（长任务显式传 `timeoutMs`） |

构建：`npm install && npm run build`，产物在 `dist/`；测试：`npm test`。
