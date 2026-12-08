# 知己 Knowledge Hub · 最新 AI 开发交接记录

最后更新：2026-12-08  
当前负责代理：Gemini（接续 Codex）

## 一、Git 状态快照

- **当前开发分支**：`feature/zh-sync-001`（基于 `feature/android-offline-foundation` @ `58c6884`）
- **远端跟踪分支**：`origin/feature/zh-sync-001`
- **已推送的阶段提交**：
  - `4157b41`：完整原样保存 Codex 此前暂存的 35 个文件（`+1862 / -28` 行）
  - `d46266a`：建立统一 AI 交接文档体系与精确 `.gitignore`
  - `d62615f`：P0 安全、本地/远端解绑区分、协议校验与负面测试
  - `6f12fcf`：P1 无关联笔记任务、任务软删除保留计时历史、计时人工区间裁决、手机端共享对象接入
  - 本次提交：递增 Android 测试版本至 `0.1.6-test`（`versionCode 7`），更新 `sync_lab/README.md` 与双端测试包校验记录
- **正式主干参考**：`origin/main` 保持在 `ec0f3af`（v0.3.1），**未做任何改动**
- **本地工作区**：干净，隔离测试构建产物位于被 `.gitignore` 忽略的 `release/sync-lab-0.1.6/` 目录。

## 二、本轮已完成工作

1. **保护 Codex 基线**：原样提交 35 个暂存文件为 `4157b41`，完成全套基线测试后已推送至 `origin/feature/zh-sync-001`。
2. **建立统一 AI 交接体系**：完善 `AGENTS.md`，新增 `docs/DEVELOPMENT_STATUS.md`、`docs/HANDOFF.md`、`docs/DECISIONS.md`，精确更新 `.gitignore`（提交 `d46266a`）。
3. **完成 P0 安全与同步可靠性加固并全部通过验证**：
   - `LanSync.java` / `SyncCenter.vue` / `syncState.js`：明确区分「撤销两端配对 (`forget`)」与「电脑离线或已撤销授权时仅解除本机配对 (`forgetLocal`)」；增强 HTTP 403/400 提示、私有 IPv4 校验与 `/pair` 协议版本校验。
   - `sync_lab/service.py`：为 `/pair` 与 `/conflicts` 补齐协议版本 `1` 强制校验及空配对码拒绝。
4. **完成 P1 双端核心业务能力并全部通过验证（提交 `6f12fcf`）**：
   - `preview-backend/main.py`、`preview-backend/timer.py`、`frontend/src/App.vue`、`sync_lab/native_rows.py`：支持无关联笔记的手机任务在 Windows 普通待办页正常显示（`手机独立任务`）；任务删除改为软删除 (`deleted_at`)，由 `focus_task_soft_delete` 触发器停止活动计时并完整保留 `timer_run`/`timer_interval` 及统计历史，支持恢复。
   - `sync_lab/conflicts.py`、`sync_lab/objects.py`、`sync_lab/windows_lab.py`、`mobile/SyncCenter.vue`：实现计时执行权/重叠区间冲突人工裁决（`keep_current` / `accept_incoming` / `keep_both` / `custom_intervals`，含 CAS 版本校验、非重叠校验与原始区间审计留存）。
   - `LanObjects.java`、`KnowledgeStore.java`、`mobile/App.vue`、`mobile/Writer.vue`：将同步分类、模板和保存筛选接入手机端实际业务页面。
5. **构建并校验双端可联调测试候选包（版本 `0.1.6-test` / `versionCode 7`）**：
   - `mobile/android/app/build.gradle` 递增默认 `versionCode` 至 `7`（`0.1.6-test`），执行 `npm run sync` + Gradle `:app:assembleDebug`，复用既有调试签名。
   - 构建 Windows 独立同步测试候选程序 `ZhijiSyncLab.exe` 与候选安装器 `ZhijiSyncLab-Setup.exe`，执行 `ZhijiSyncLab-Setup.exe --verify` 返回 `0`。
   - 隔离工作台启动自测通过：`/` 返回前端页面，`/api/health` 返回 `desktop_ready=True, sync_lab=True`，`/api/auth/status` 返回 `needs_setup=True, authenticated=False`。
   - **构建产物 SHA-256（位于未纳入 Git 的本地 `release/sync-lab-0.1.6/`）**：
     - `ZhijiSyncLab.exe`（23,338,496 字节）：`C513970182F276F84BEA0DAAF250AF2BD77DF8C3A485B1604153F65FBFA1AFDC`
     - `ZhijiSyncLab-Setup.exe`（23,360,000 字节）：`E3F3DD71C669FF125301ED746854772DCB14F6F0B0EC6DEFB8AB9C83E4634ACA`
     - `zhiji-android-0.1.6-test-vc7.apk`（5,582,809 字节，包名 `com.zhiji.knowledgehub.test`，`0.1.6-test` / `versionCode 7`）：`67F62B02380F7BDD6B357F3E3FF3C2BE18D57DCB753C718B591BCF0B036AB5D3`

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

- **当前等待用户使用合成资料开展真机双端联调验收**：
  1. 在隔离测试环境运行 `ZhijiSyncLab.exe`（或 `ZhijiSyncLab-Setup.exe`），在手机覆盖安装 `zhiji-android-0.1.6-test-vc7.apk`（安装前建议先导出旧测试版备份）。
  2. 按真机清单完成配对、双向同步、断网重连、冲突比较/合并、计时冲突裁决与离线本地解绑实测，并记录实体机反馈。
- **P2（非阻塞体验优化）**：
  1. 统一双端同步中心视觉样式与交互细节（延续灰绿色中文规范）。
  2. 优化移动端分类选择弹窗体验。
  3. 补充历史附件引用全链路与大容量 4 GiB 压力验证。
