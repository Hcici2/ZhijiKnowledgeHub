# Android 离线基础工程

使用 Vue 3 和 Capacitor 8.4.3 打包本机静态资源。调试包标识为 com.zhiji.knowledgehub.test，名称为“知己测试版”。最低 Android API 24，编译和目标 API 36。开发版只使用合成资料。笔记具有 UUID，保存操作等待 IndexedDB 事务提交。当前未实现账户隔离、原生资料备份和跨设备同步。清除应用数据或卸载可能清空本地笔记。

## 本地验证

在 mobile 目录执行 npm ci、npm test、npm run sync。配置兼容的 JDK 和 Android SDK 后，在 android 目录运行 gradlew.bat assembleDebug。在隔离设备上安装生成的调试 APK，打开飞行模式，写入中文笔记，在结束应用进程并重新启动后核对正文、分类、标签。用同包名同签名的下一版覆盖安装，再核对数据。成功后才确认 Capacitor 路线适用于基础应用。

## 后续实施与验收

1. 在真实 Android WebView 验证软键盘、系统返回、离线冷启动、升级保留资料。接入已有视觉资源。当前界面使用独立的最小 Vue 实现，桌面 Vue 组件和 Windows 后端均未迁入。
2. 建立独立本地账户与可迁移的数据层，评估 SQLite；通过 Android 文件选择器导入附件，复制到应用私有目录，保存内容哈希。以独立资料执行备份、全新恢复和版本迁移，再启用正式资料。
3. 移植任务、持久化计时区间、日回顾与历史版本；在进程回收、锁屏、跨午夜和两次恢复时核对累计时间和事件唯一性。
4. 局域网配对采用用户双端确认、设备身份和加密传输。为实体与操作分别分配 UUID，使用版本号、持久发送队列、删除标记、附件哈希和幂等确认。并发修改保存双方版本；并发活动计时显式协调，断线时两端均可独立工作。通过断线重传、重复投递、冲突保留及不兼容协议拒绝写入后，再评估跨网同步。
5. Android 使用独立签名密钥与递增 versionCode；另行验证密钥离线备份、覆盖升级与失败恢复。程序版本、数据库版本及同步协议版本分别记录。当前未创建发布密钥。


## 两版隔离验收包

使用 JDK 21、API 36、Build-Tools 35.0.0、Gradle 8.14.3、AGP 8.13.0。执行 npm run sync 后，在 android 目录分别运行 gradlew.bat assembleDebug -PtestBuildNumber=1 和 -PtestBuildNumber=2，每次构建结束立即另存 APK。两次使用同一 ANDROID_USER_HOME 及同一调试密钥，得到 0.1.0-test 和 0.1.1-test。在独立设备安装第一版，创建合成资料后直接覆盖安装第二版。公开 Android 版本及正式签名另行管理，不更新 Windows 的 GitHub Releases 最新版本指向。
