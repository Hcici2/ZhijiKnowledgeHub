# 知己 Knowledge Hub · 最新 AI 开发交接记录

最后更新：2026-12-08  
当前负责代理：Gemini（接续 Codex）

## 一、Git 状态快照

- **当前开发分支**：`feature/zh-sync-001`（基于 `feature/android-offline-foundation` @ `58c6884`）
- **远端跟踪分支**：`origin/feature/zh-sync-001`
- **已推送的基线提交**：`4157b41c0439e4578a31cbed2dabaf516eccb11a`（完整原样保存 Codex 此前暂存的 35 个文件、`+1862 / -28` 行）
- **正式主干参考**：`origin/main` 保持在 `ec0f3af`（v0.3.1），**未做任何改动**
- **本地工作区**：当前正在提交统一 AI 交接文档与精确 `.gitignore` 规则，无遗失代码。

## 二、本轮已完成工作

1. **保护 Codex 基线**：原样提交 35 个暂存文件为 `4157b41`，完成全套基线测试后已推送至 `origin/feature/zh-sync-001`。
2. **复核并运行完整基线验证**：
   - `frontend`：`vue-tsc -b && vite build` 通过，`node --test tests/*.test.mjs` **18/18 通过**。
   - `mobile`：`vite build` 通过，`npm test` **4/4 通过**。
   - `preview-backend`：`test_attachments`、`test_batch_organize`、`test_timer` **全部通过**。
   - `sync_lab`：`test_sync_lab`、`test_safety`、`test_native_rows`、`test_release_migration` **6/6 通过**。
   - Android 单元测试（`:app:testDebugUnitTest`，离线 Robolectric）：`DeskTest` (9/9)、`VaultTest` (1/1)、`LockGateTest` (1/1)、`LanTest` (2/2) **全部通过**。
   - 跨端真实 TLS 主机联调：`sync_lab/host_exchange_test.py` 在局域网地址上通过（双向笔记、附件哈希、任务、每日回顾验证成功）。
3. **建立统一 AI 交接体系**：完善 `AGENTS.md`，新增 `docs/DEVELOPMENT_STATUS.md`、`docs/HANDOFF.md`、`docs/DECISIONS.md`，并精确更新 `.gitignore` 只放行必要源码、测试与公开文档。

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
$env:PYTHONPATH = "sync_lab"; preview-backend\.venv\Scripts\python.exe -m unittest discover -s sync_lab -p "test_*.py" -v

# 4. Android App 单元测试（只运行 :app:testDebugUnitTest，避免离线解析 :capacitor-android 的未缓存测试依赖）
# 需通过 --init-script 向 Test 任务注入 robolectric.offline=true 与 robolectric.dependency.dir=<ANDROID_TOOLS>\robolectric-test\verified
& "<ANDROID_TOOLS>\gradle\bin\gradle.bat" -p mobile\android :app:testDebugUnitTest --offline --console=plain
```

## 四、当前阻塞与已知注意点

1. **Gradle 测试目标**：必须运行 `:app:testDebugUnitTest`（而非根任务 `testDebugUnitTest`），否则 `:capacitor-android` 在 `--offline` 下会因未缓存 `mockito-core`/`org.json` 而失败。
2. **Robolectric 离线模式**：不传 `robolectric.offline=true` 和 `robolectric.dependency.dir` 会尝试联网下载 Android 9 jar 导致卡住。
3. **实体机验收待完成**：当前仅有主机端模拟与同机局域网 TLS 联调证据，真机跨 Wi-Fi 验收待 P0/P1 修复并构建新测试包后进行。

## 五、剩余任务与下一步最小操作

- **立即执行（P0）**：
  1. 修复 Android 端解绑逻辑：区分「远端撤销 + 本地清理」与「电脑离线/已撤销时的本机安全强制解绑」，并在 `SyncCenter.vue` 给出清晰中文交互与确认。
  2. 补充 P0 自动化与负面测试：协议版本不兼容拒绝写入、断线重连/重试恢复、重复操作篡改拒绝、TLS 指纹不匹配、失效/重放配对码、失效令牌、删除不破坏历史/计时记录、附件中断恢复与 Tink v2/v1 加密备份验证。
  3. 补充 `SyncCenter.vue` 移动端交互验证测试。
- **紧随其后（P1）**：
  1. 支持 Windows 正常显示手机创建的无关联笔记任务。
  2. 支持手机删除任务后 Windows 待办页软隐藏且保留计时历史。
  3. 完善计时执行权冲突与人工区间裁决、共享对象业务衔接。
- **测试版交付**：
  - 每次变更 APK 内容后递增 `mobile/android/app/build.gradle` 的 `versionCode`，重新构建 Windows 独立同步候选程序与 Android 调试 APK，记录 SHA-256 哈希、提交号与完整双端联调手册。
