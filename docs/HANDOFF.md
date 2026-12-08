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
2. **建立统一 AI 交接体系**：完善 `AGENTS.md`，新增 `docs/DEVELOPMENT_STATUS.md`、`docs/HANDOFF.md`、`docs/DECISIONS.md`，精确更新 `.gitignore`（提交 `d46266a`）。
3. **完成 P0 安全与同步可靠性加固并全部通过验证**：
   - `LanSync.java` / `SyncCenter.vue` / `syncState.js`：明确区分「撤销两端配对 (`forget`)」与「电脑离线或已撤销授权时仅解除本机配对 (`forgetLocal`)」；增强 HTTP 403/400 提示、私有 IPv4 校验与 `/pair` 协议版本校验。
   - `sync_lab/service.py`：为 `/pair` 与 `/conflicts` 补齐协议版本 `1` 强制校验及空配对码拒绝。
4. **完成 P1 双端核心业务能力并全部通过验证**：
   - `preview-backend/main.py`、`preview-backend/timer.py`、`frontend/src/App.vue`、`sync_lab/native_rows.py`：支持无关联笔记的手机任务在 Windows 普通待办页正常显示（`手机独立任务`）；任务删除改为软删除 (`deleted_at`)，由 `focus_task_soft_delete` 触发器停止活动计时并完整保留 `timer_run`/`timer_interval` 及统计历史，支持恢复。
   - `sync_lab/conflicts.py`、`sync_lab/objects.py`、`sync_lab/windows_lab.py`、`mobile/SyncCenter.vue`：实现计时执行权/重叠区间冲突人工裁决（`keep_current` / `accept_incoming` / `keep_both` / `custom_intervals`，含 CAS 版本校验、非重叠校验与原始区间审计留存）。
   - `LanObjects.java`、`KnowledgeStore.java`、`mobile/App.vue`、`mobile/Writer.vue`：将同步分类、模板和保存筛选接入手机端实际业务页面（分类筛选/选择器、套用模板、快捷筛选）。
   - 验证结果：前端构建 + 18/18 单测、移动端构建 + 7/7 单测、`preview-backend`（`test_attachments` / `test_batch_organize` / `test_timer` 含软删除触发器）、`sync_lab` 8/8 测试、Android `LanTest` 4/4 + 跨端真实 TLS 联调全部通过。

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

- **立即执行（P1）**：
  1. 支持 Windows 正常显示手机创建的无关联笔记任务。
  2. 支持手机删除任务后 Windows 待办页软隐藏且保留计时历史（不触发级联销毁 `timer_run` / `timer_interval`）。
  3. 完善计时执行权冲突的人工区间裁决与共享对象（分类/标签/模板）业务页面衔接。
- **测试版交付**：
  - 递增 `mobile/android/app/build.gradle` 的 `versionCode`（至 `7` / `0.1.6-test`），重新构建 Windows 独立同步候选程序与 Android 调试 APK，记录 SHA-256 哈希、提交号与完整双端联调手册。
