# 知己 Knowledge Hub · 最新 AI 开发交接记录

最后更新：2026-12-08  
当前负责代理：Gemini（ZH-SYNC-003-C1 Windows 同步中心界面）

## 一、Git 状态快照

- **当前开发分支**：`feature/zh-sync-001`（基于 `feature/android-offline-foundation` @ `58c6884`）
- **远端跟踪分支**：`origin/feature/zh-sync-001`
- **已推送的阶段提交**：
  - `4157b41`：完整原样保存 Codex 此前暂存的 35 个文件（`+1862 / -28` 行）
  - `d46266a`：建立统一 AI 交接文档体系与精确 `.gitignore`
  - `d62615f`：P0 安全、本地/远端解绑区分、协议校验与负面测试
  - `6f12fcf`：P1 无关联笔记任务、任务软删除保留计时历史、计时人工区间裁决、手机端共享对象接入
  - `b333135`：递增 Android 测试版本至 `0.1.6-test`（`versionCode 7`），记录双端测试包校验哈希
  - `080b25e`（ZH-SYNC-003 第一阶段）：将局域网同步运行服务正式集成进 Windows 主后端 (`preview-backend/sync_runtime.py` + `preview-backend/main.py`)，升级为每库持久 CA 根证书固定 + 跨 IP 自动签发叶子证书 (`sync_lab/service.py` / `sync_lab/discover.py`)，并新增纯本地离线 SVG 二维码生成 (`preview-backend/qr_local.py`)
  - `d1538a1`（ZH-SYNC-003 第二阶段）：新增 Android 自动同步协调器 (`mobile/syncCoordinator.js`)，接入笔记保存/任务变更/网络恢复/回到前台触发与草稿延迟刷新 (`mobile/App.vue`、`mobile/TimeDesk.vue`、`KnowledgeStore.java`)，支持 CA 根指纹跨 IP 自动发现重连、仅 Wi-Fi 同步附件策略 (`LanSync.java`) 并引入离线二维码解码库 (`jsqr`)
  - `aafea0e`：补齐阶段一、阶段二交接记录与实测复核基线
  - 本次提交（ZH-SYNC-003-C1）：在 Windows 设置中心实现统一灰绿色独立组件版「设备与同步」同步中心界面（`frontend/src/sync.ts`、`SyncCenter.vue`、`SyncPairingCard.vue`、`SyncConflictPanel.vue`），复用 `sync_runtime.py` 全套接口并补齐单元测试与隔离浏览器全流程验证
- **正式主干参考**：`origin/main` 保持在 `ec0f3af`（v0.3.1），**未做任何改动**
- **本地工作区**：干净，隔离构建产物目录（如 `release/sync-lab-0.1.6/`）已由 `.gitignore` 忽略。

## 二、ZH-SYNC-003 断点复核结果（已完成与中断位置）

上一轮在推送第二阶段提交 `d1538a1` 后因 API 网络连接异常（`tls: bad record MAC`）中断，未留存未提交脏文件，现已完整复核并进入第三阶段：

1. **第一阶段（`080b25e`）已核实通过**：
   - `preview-backend/sync_runtime.py` 提供 `/api/sync/status`、`/api/sync/settings`、`/api/sync/pair/start`、`/api/sync/check`、`/api/sync/devices/{id}/revoke`、`/api/sync/conflicts`、`/api/sync/conflicts/{id}`、`/api/sync/conflicts/{id}/resolve` 全套接口；`/api/health` 返回 `sync_integrated: true`。
   - `preview-backend/test_sync_runtime.py` 实测通过 **2/2**（本地二维码 SVG 矩阵校验、服务启停/配对/跨 IP 证书链重连与冲突处理）。
   - `sync_lab` 全套测试实测通过 **8/8**（`test_native_rows`、`test_release_migration`、`test_safety`、`test_sync_lab`）。
   - `preview-backend` 核心后端测试实测通过（`test_attachments` 1/1、`test_batch_organize` 1/1、`test_timer` 4/4）。
2. **第二阶段（`d1538a1`）已核实通过**：
   - `frontend` 构建成功，单元测试 **18/18** 通过。
   - `mobile` 构建成功，JS 单元测试 **7/7** 通过（注：`syncCoordinator.js` 专属回归测试将在第四阶段补齐）。
   - Android `:app:testDebugUnitTest`（离线 Robolectric）实测通过 **15 项通过、0 失败**（`ExampleUnitTest` 1/1、`DeskTest` 9/9、`LockGateTest` 1/1、`VaultTest` 1/1、`LanTest` 3/3；`LanTest.windowsTlsRoundTrip` 需由 `host_exchange_test.py` 提供实时 TLS 夹具，故单跑时跳过 1 项，将在第四阶段执行完整跨实现 TLS 回归）。
3. **第三阶段子任务 C1（Windows 同步中心界面，本次已完成）**：
   - 新增纯 TypeScript 同步 API 与状态/格式化模块 `frontend/src/sync.ts`（含状态文案、时间戳与 3 分钟倒计时、防注入 SVG Data URL 转换、冲突合并/计时区间辅助与统一请求错误处理）。
   - 新增独立 Vue 组件：
     - `frontend/src/components/SyncCenter.vue`：同步状态概览、最近同步时间、已连接设备与在线状态、自动同步设置（服务开关/自动同步变更/IP 变化自动重连/仅 Wi-Fi 同步附件/监听网卡地址）、立即同步入口、设备授权撤销（行内二次确认）、冲突记录入口及最近同步记录折叠区。
     - `frontend/src/components/SyncPairingCard.vue`：离线 SVG 二维码展示、3 分钟实时倒计时、只读手动配对串、一键复制与重新生成。
     - `frontend/src/components/SyncConflictPanel.vue`：冲突列表、正文逐行差异对比（电脑端独有/手机端独有）、双端对比、手动合并、计时区间人工裁决与行内二次确认。
   - `frontend/src/App.vue` 仅做最小接入：识别 `/api/health` 的 `sync_integrated`，在设置中心「设备与同步」分组挂载 `<SyncCenter>`，数据版本变化时联动刷新概览与分类。
   - **已验证证据**：
     - `frontend` 构建（`vue-tsc -b && vite build`）通过，单元测试 **23/23** 通过（含新增 `frontend/tests/sync.test.mjs` 5 项）。
     - 隔离测试目录启动本地预览 `http://127.0.0.1:18769`，在真实浏览器完成账号初始化与全流程交互验证：状态切换、自动同步设置保存、立即同步检查、离线二维码渲染与手动配对串复制、合成在线设备展示与撤销授权、合成笔记冲突差异对比与手动合并裁决、最近同步记录、以及桌面（1280×860）与窄屏（390×844）无横向溢出验证。
4. **当前尚未完成（下一步最小任务）**：
   - Android 端 `mobile/SyncCenter.vue` 尚未消费 `coordinator` 实时状态、扫码配对（`jsqr`）、自动同步/自动重连/仅 Wi-Fi 同步附件开关及统一灰绿视觉卡片。
   - Windows 候选入口与桌面顶栏同步快捷状态/自动刷新（按需后续补充），以及第四阶段回归测试与双端候选构建。

## 三、可复用开发环境与构建/测试方法

请直接复用本机已有工具链，**不要重复下载安装**（以下用 `<ANDROID_TOOLS>` 代表本机已集中部署的 Android 工具链根目录，不写入个人敏感路径）：

- **Node.js / npm**：`Node v24.15.0` / `npm 11.12.1`，`frontend/node_modules` 与 `mobile/node_modules` 已就绪。
- **Python 隔离测试环境**：仓库内 `preview-backend/.venv`（已安装 `preview-backend/requirements.txt` 与 `cryptography`；`.venv` 已被 `.gitignore` 忽略）。
- **Android 离线工具链（环境变量）**：
  - `JAVA_HOME=<ANDROID_TOOLS>\jdk`（OpenJDK 21）
  - `ANDROID_HOME=<ANDROID_TOOLS>\sdk`、`ANDROID_SDK_ROOT=<ANDROID_TOOLS>\sdk`（API 36、Build-Tools 35.0.0）
  - `GRADLE_USER_HOME=<ANDROID_TOOLS>\gradle-cache`
  - `ANDROID_USER_HOME=<ANDROID_TOOLS>\android-user`（复用既有调试签名，禁止读取/覆盖 keystore）
  - Gradle 可执行文件：`<ANDROID_TOOLS>\gradle\bin\gradle.bat`（Gradle 8.14.3）
  - Robolectric 离线 jar 目录：`<ANDROID_TOOLS>\robolectric-test\verified`

### 常用验证命令（仓库根目录运行）

```powershell
# 1. 前端构建与单测
cd frontend; npm run build; node --test tests/*.test.mjs

# 2. 移动端前端构建与单测
cd mobile; npm run build; npm test

# 3. 后端与 sync_lab Python 单元测试
preview-backend\.venv\Scripts\python.exe -m unittest discover -s preview-backend -p "test_attachments.py"
preview-backend\.venv\Scripts\python.exe -m unittest discover -s preview-backend -p "test_batch_organize.py"
preview-backend\.venv\Scripts\python.exe -m unittest discover -s preview-backend -p "test_timer.py"
preview-backend\.venv\Scripts\python.exe -m unittest discover -s preview-backend -p "test_sync_runtime.py" -v
$env:PYTHONPATH = "sync_lab"; preview-backend\.venv\Scripts\python.exe -m unittest discover -s sync_lab -p "test_*.py" -v

# 4. Android App 单元测试（只运行 :app:testDebugUnitTest，避免离线解析 :capacitor-android 的未缓存测试依赖）
# 需通过 --init-script 向 Test 任务注入 robolectric.offline=true 与 robolectric.dependency.dir=<ANDROID_TOOLS>\robolectric-test\verified
& "<ANDROID_TOOLS>\gradle\bin\gradle.bat" -p mobile\android :app:testDebugUnitTest --offline --console=plain
```

## 四、当前阻塞与已知注意点

1. **Gradle 测试目标**：必须运行 `:app:testDebugUnitTest`（而非根任务 `testDebugUnitTest`），否则 `:capacitor-android` 在 `--offline` 下会因未缓存 `mockito-core`/`org.json` 而失败。
2. **Robolectric 离线模式**：不传 `robolectric.offline=true` 和 `robolectric.dependency.dir` 会尝试联网下载 Android 9 jar 导致卡住。
3. **实体机验收待完成**：当前仅有主机端模拟与同机局域网 TLS 联调证据，真机跨 Wi-Fi 验收须待本轮构建 `0.1.7-test`（`versionCode 8`）及 Windows 集成候选版后由真实设备执行。

## 五、剩余任务与下一步最小操作

1. **第三阶段 C2（下一步最小任务）**：升级 Android 端 `mobile/SyncCenter.vue` 与相关接入（消费 `syncCoordinator.js` 实时状态、`jsqr` 扫码配对、自动同步/自动重连/仅 Wi-Fi 同步附件开关、统一灰绿视觉卡片），完成后提交并推送。
2. **第四阶段**：补齐自动同步协调器、断网恢复、CA 指纹跨 IP 重新发现、冲突保护与草稿安全全套自动化与跨实现 TLS 回归测试。
3. **第五阶段**：完成 Android 同步中心与双端联调实机界面核验。
4. **第六阶段**：构建 Windows 完整集成候选版及 Android `0.1.7-test`（`versionCode 8`）APK，核对 SHA-256 哈希、隔离启动自测并同步交接记录与远程推送。
