# 开发状态历史快照 · 已冻结

2026-12-15 及此前的阶段记录仅供追溯。当前工作请看[交接页](HANDOFF.md)，下文日期及待办不再更新。

最后更新：2026-12-08

## 一、版本基线

| 端 | 当前状态 | 关键版本/分支 | 说明 |
|---|---|---|---|
| Windows 正式版 | 已发布并稳定运行 | `main` (`ec0f3af`) / `v0.3.1` | 正式独立桌面软件，具备正式签名、GitHub 在线升级与资料迁移能力。**开发期禁止改动正式安装与真实资料。** |
| Android 离线基础版 | 阶段完成 | `feature/android-offline-foundation` (`58c6884`) / `0.1.4-test` (`versionCode 5`) | 独立 APK（`com.zhiji.knowledgehub.test`），支持离线 SQLite 笔记、中文检索、分类标签、回收站、草稿保护、附件、历史版本、应用锁、备份恢复、任务计时与每日回顾。 |
| 双端局域网同步（ZH-SYNC-001 / ZH-SYNC-003） | 阶段三 C1/C2 及 C3-A（Android 同步状态模型与协调器订阅）已完成，待推进 C3-B（`SyncCenter.vue` 界面） | `feature/zh-sync-001`（目标 Android `0.1.7-test` / `versionCode 8`） | 已完成 Windows 集成同步运行服务、CA 根指纹跨 IP 自动重连、本地 SVG 二维码、Android 自动同步协调器与统一可订阅实时状态快照、Windows 灰绿「设备与同步」界面及应用级自动刷新与乐观版本草稿保护；下一步推进 C3-B（Android `SyncCenter.vue` 界面）、C4（手机扫码配对）、D1 专项回归与双端候选构建。 |

## 二、ZH-SYNC-003 阶段进展

| 阶段 | 状态 | 提交 / 证据 | 说明 |
|---|---|---|---|
| 第一阶段：Windows 集成同步运行服务与跨 IP 安全重连 | 已完成并复核 | `080b25e` | `preview-backend/sync_runtime.py` 托管在 FastAPI 生命周期内，暴露 `/api/sync/*` 接口；采用每库持久 CA 根证书 + 按私网 IP 动态签发叶子证书；`qr_local.py` 纯本地离线生成配对 SVG；`test_sync_runtime.py` 2/2 与 `sync_lab` 8/8 通过。 |
| 第二阶段：Android 自动同步协调器、CA 重发现与 Wi-Fi 附件策略 | 已完成并复核 | `d1538a1` | `mobile/syncCoordinator.js` 实现防抖合并、单飞互斥、退避重试与草稿保护延迟刷新；`LanSync.java` 实现 2 级证书链 CA 指纹校验、UDP 发现自动重定位、仅 Wi-Fi 附件传输及 `NetworkCallback`/前台事件通知；Android 单元 15 项通过，移动端 JS 7/7 通过。 |
| 第三阶段 C1：Windows 同步中心界面 | 已完成并浏览器实测通过 | `7fb14b8`（`frontend` 23/23 单测 + 隔离预览浏览器验收） | 在 Windows 设置中心「设备与同步」以独立 Vue 组件（`SyncCenter.vue`、`SyncPairingCard.vue`、`SyncConflictPanel.vue` + `sync.ts`）实现统一灰绿界面：同步状态、自动同步设置、已连接设备、最近同步时间、配对二维码及手动配对串、设备授权撤销、立即同步入口、冲突可视化对比与裁决。 |
| 第三阶段 C2：Windows 自动刷新与草稿保护 | 已完成并浏览器实测通过 | `058ce55`（`frontend` 27/27 单测 + `test_version_guard` 1/1 + 隔离预览实时同步验收） | 新增应用级 `syncWatcher.ts` 单通道监听（支持锁定/退出/同步关闭自动停止、防重复轮询与过期响应丢弃），实现知识库/阅读/待办/每日回顾静默刷新（保留选中、搜索、筛选与滚动位置）、编辑草稿保护与远端提示横幅，以及后端 `expected_updated_at` HTTP 409 乐观版本校验。 |
| 第三阶段 C3-A：Android 同步实时状态与协调器测试 | 已完成并定向单测通过 | `f26cd88` / `80bee35` / `0eb898e`（`mobile/tests/sync.test.mjs` 10/10 通过） | 在 `mobile/syncState.js` 与 `mobile/syncCoordinator.js` 提供统一可订阅的 8 态实时快照（未配对/已连接/同步中/等待重试/离线/授权撤销/协议异常/待处理冲突）、可靠待同步数与最近成功时间（缺省显示「未知」）、人类可读提示，完整保留既有防抖、单飞、退避与草稿保护并补齐定向单测。 |
| 第三阶段 C3-B：Android 同步中心界面 | 待开始（下一步） | — | 升级 Android `mobile/SyncCenter.vue`（消费 `syncCoordinator.js` 实时订阅状态、自动同步/重连/Wi-Fi 附件开关、冲突裁决与灰绿统一视觉卡片）。 |
| 第三阶段 C4：手机扫码配对 | 待开始 | — | 接入离线 `jsqr` 二维码扫码与相册识别完成手机端一键配对。 |
| 第四阶段 D1：同步专项测试与全量回归 | 待开始 | — | 登记专项项：**同步状态统计准确性及最近成功同步时间核查与回归**；补齐 `syncCoordinator.js` 单元测试、Android CA 重发现与 Wi-Fi 策略单测、跨实现真实 TLS 联调（`host_exchange_test.py`）与前后端全量回归。 |
| 第五阶段：实际运行界面截图与视觉交互检查 | 待开始 | — | 在隔离测试账号下通过浏览器验证桌面与移动端同步中心交互并留存界面检查证据。 |
| 第六阶段：Windows 集成候选版与 Android `0.1.7-test` (`versionCode 8`) 构建 | 待开始 | — | 构建 Windows 完整集成候选程序/安装器与 Android `0.1.7-test`（`versionCode 8`）APK，核验哈希与隔离自测。 |

## 三、前期已完成基础能力（ZH-SYNC-001 A/B/C 阶段）

### A 阶段：全局 UUID、数据模型、安全配对与笔记双向同步
- **已通过源码与主机/TLS 测试**：
  - Windows 保留原整数主键，通过 `sync_ids` + SQLite 触发器记录笔记变更 (`sync_changes`)。
  - Windows 私网 HTTPS 服务（TLS >= 1.2，每库持久 ECDSA CA 根身份 + IP SAN 叶子证书链 + CA SHA-256 指纹固定）、3 分钟一次性配对码 (`ZH1|ip|port|pin|code`)、Bearer 令牌摘要持久化与解绑撤销。
  - Android 端 `LanSync.java` 持久化发送队列 (`lan_queue`)、检查点游标、幂等收据校验、重复同步防护、并发冲突双版本留存。
  - P0 已加固：显式区分「撤销两端配对 (`forget`)」与「仅解除本机配对 (`forgetLocal`)」；全接口强校验 `protocol == 1`；补齐安全与可靠性负面测试。

### B 阶段：附件、历史版本、回收站、分类标签与冲突保护
- **已通过源码与主机/单元测试**：
  - 附件按 SHA-256 标识、64 KiB 分块上传下载、`.part` 暂存校验后原子可见、单件 256 MiB 上限、断点续传与仅 Wi-Fi 传输策略。
  - 笔记软删除墓碑同步、历史版本双向同步、笔记/任务/每日回顾冲突比较与人工合并。
  - 同步分类、模板、保存筛选已接入移动端业务页面及 Windows `categories`。

### C 阶段：任务、计时、每日回顾同步与跨设备恢复
- **已通过源码与主机/单元测试**：
  - 任务、每日回顾、计时执行区间的双向对象通道 (`objects.py` / `LanObjects.java`)。
  - Windows `note_tasks` 支持无关联笔记任务与软删除 (`deleted_at`)，软删除由触发器结束活动计时并 100% 保留计时统计历史。
  - 计时执行权与重叠区间冲突支持双端人工区间裁决（保留已有、采用传入、双方分别保留、自定义非重叠区间）与原始区间审计。
  - Android 加密备份升级至 Tink Streaming AEAD v2（解压上限 4 GiB，兼容 v1 解密，26 MiB 往返与篡改拒绝已通过 `DeskTest` 9/9）。

## 四、已验证项 vs 尚未验证项（如实记录）

- **已验证（本地源码 / 单元 / 隔离浏览器与同主机 TLS 测试）**：
  - `frontend` 构建（`vue-tsc -b && vite build`）与 **27/27** 单元测试（含 `tests/sync.test.mjs` 5 项、`tests/sync-watcher.test.mjs` 4 项，基线 `058ce55`）。
  - `mobile` 定向同步单测 `node --test mobile/tests/sync.test.mjs`：**10/10 通过**（C3-A，本次实测）；`mobile` 构建与其它 4 项单测维持基线 `d1538a1`（本轮按范围限制未重跑全量回归）。
  - `preview-backend`：`test_version_guard` (1/1，本次新增)；基线 `test_attachments` (1/1)、`test_batch_organize` (1/1)、`test_timer` (4/4)、`test_sync_runtime` (2/2)（基线 `aafea0e`）。
  - Windows C1/C2 隔离浏览器端到端验证（`http://127.0.0.1:18769`，独立临时库 + 本地 HTTPS `/pair` & `/exchange` 模拟同步）：同步中心完整交互、知识库自动出现手机新增笔记、阅读中笔记自动安全更新、编辑中草稿不被覆盖与远端更新提示、旧草稿保存触发 HTTP 409 防静默覆盖、搜索关键词/筛选条件/选中笔记在刷新后保留、单通道轮询无重复请求且退出登录后停止监听。
  - `sync_lab`：`test_native_rows`、`test_release_migration`、`test_safety`、`test_sync_lab` 共 8/8 通过（基线 `aafea0e`）。
  - Android `:app:testDebugUnitTest`（离线 Robolectric）：15 项通过（基线 `aafea0e`）。
- **尚未验证（禁止视为已通过）**：
  - ZH-SYNC-003 C3-B（Android `mobile/SyncCenter.vue` 界面升级）与 C4（手机扫码配对）（尚未实施）。
  - ZH-SYNC-003 D1 专项任务：同步状态统计准确性与最近成功同步时间核查、自动同步协调器、CA 跨 IP 重发现与 Wi-Fi 附件策略的端到端回归测试。
  - 实体 Android 手机与 Windows 电脑跨 Wi-Fi 真实局域网联调、断网重连、切后台、锁屏、进程回收、重启与多机型 UDP 组播/系统防火墙表现。
  - Android 应用锁真机系统锁屏认证、最近任务遮罩、闹钟实机响铃与 4 GiB 级极限压力测试。

2026-12-15 · C3-B · 同步概览接入实时订阅，移动构建及 10 项同步测试通过。下一步验证操作与冲突比较。

2026-12-15 · C3-C · 统一手动排队、解绑失效与冲突阅读，12 项定向测试和构建通过。下一步检查窄屏。

2026-12-15 · C3-D · Edge 390px 合成桥接验收通过，已截图深浅色与检查长正文、偏好、返回。真机待测。

2026-12-15 · C4 · 本地拍照和相册二维码解码，Windows 矩阵与 jsQR 互通测试通过。相机授权和拒绝仍需真机验证。

2026-12-15 · D1 · 修订校验、失败重试、协议与同步回执保护，桌面前端 28、移动 JS 19、服务端定向 11 项通过。仅主机测试，真机待验收。

2026-12-15 · D2 · 候选软件源码 31adb1e，测试至 124b911。Android 主机 16 项通过，含 Windows TLS 双向交换、身份重定位；隔离安装与窗口退出通过。详见 docs/ZH-SYNC-003.md，下一步为合成资料真机断网自动恢复验收。
