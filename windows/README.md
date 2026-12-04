# 知己 Windows 桌面应用与发布操作

## 打开与退出

双击带书本图标的「知己」。窗口由 Windows Forms 与 Microsoft Edge WebView2 承载，同一资料目录只运行一个窗口。重复启动会激活原窗口。设置里的「关于知己」提供软件更新和退出，托盘菜单提供打开、更新和退出。数据备份入口仍在设置的「本地备份」。

关闭窗口前请保存或明确放弃未提交草稿。活动计时可以继续留在托盘，也可以结束计时并退出。默认浏览器仍可访问运行中服务的回环地址。Windows 需要 x64、.NET Framework 和已安装的 WebView2 Evergreen Runtime。构建 SDK 来自 NuGet 的 Microsoft.Web.WebView2 1.0.2903.40，构建脚本核对固定摘要，包内附微软许可与通知。

## 资料位置和回退

程序代际存放于 %LOCALAPPDATA%\Programs\Zhiji-N1\versions。current.txt 指向当前代际。%LOCALAPPDATA%\ZhijiKnowledgeHub\N1 下的 data、config、webview、updates、runtime、logs 和 backups 分别保存资料、偏好、浏览器配置、更新缓存、运行状态、日志和备份。既有自定义附件路径继续使用。

更新锁定启动器与服务，先备份账号、数据库、配置 JSON 和登记的附件原件，然后在副本中迁移。缺少原件、数据库版本过高、SQLite 完整性或外键校验失败都会阻止更新。资料版本 2 记录于 schema_migrations。更新时在替换数据库前保留恢复日志与数据库副本；若意外中断，下次运行可信安装器先恢复原代际和原库，再重新尝试安装。手工恢复请将备份解压到新的隔离资料根，将配置放回 config，对照附件并验证账户后再切换。WebView 的登录会话、界面偏好保留在原用户目录，升级 ZIP 不含整个浏览器配置。普通卸载保留用户目录。

## 构建与签名

使用 Windows x64、CPython 3.13、现有后端依赖及 Vite 生产构建。设置 ZHIJI_WEBVIEW2_NUPKG 为已下载的 Microsoft.Web.WebView2 1.0.2903.40 nupkg 的绝对路径。开发验收执行以下命令（在仓库根目录运行）。

~~~powershell
New-Item -ItemType Directory -Force trial
./windows/build-trial.ps1 -Output trial -Python python -Sdk $env:ZHIJI_WEBVIEW2_NUPKG
python windows/tests/test_upgrade.py trial
~~~

验收包固定同一临时证书，只允许 --isolated 路径；合成资料和模拟桌面位于隔离目录。临时私钥仅在构建进程中生成和签名。正式版本必须使用独立保管、可恢复的长期发布私钥，不能用临时签名代替。客户端只包含 DER 发布证书的 SHA-256 指纹。

## 正式发布顺序

1. 功能分支通过前后端、安装、跨版本及数据恢复测试，用户验收后合并 main。记录远端提交和唯一递增的三段版本号。
2. 在干净检出上构建 Vue。以长期发布证书的公钥执行 python windows/build.py <输出目录> --version X.Y.Z --certificate <发布证书.cer>。不带私钥的构建机不能签名或授权发布。
3. 核对源码、包大小、SHA-256、迁移与更新日志。离线签名机运行 windows/sign-release.ps1，为已验收版本生成 zhiji-release.p7m。向脚本传入包含私钥的发布证书对象。保留原始签名材料、源码提交及测试记录。签名清单不等于对 EXE 的 Windows Authenticode 签名。
4. 获得单次公开发布授权后，在该提交上创建新版本标签及 GitHub Release，将 Zhiji-Setup-x64.exe 和 zhiji-release.p7m 作为同一正式 release 的附件。先草稿核对，再发布为 latest。仓库当前公开，无需在客户端保存访问令牌。不要把试验包用作正式 release。
5. 客户端按用户偏好后台检查，或从「软件更新」手动检查。默认自动检查开启、自动下载关闭。显式按「安装更新」才触发安装。校验固定发布证书、CMS 签名、声明的版本、大小及包摘要后才可安装。程序启动和离线编辑不依赖 GitHub。
6. 网络受限时可将同一签名包与清单复制至同一文件夹，通过「选离线更新清单」验证，再选择「下载或重试」及「安装更新」。安装包不能替代签名清单。长期签名密钥丢失或泄露应暂停分发并通过独立可信渠道重新建立信任。

## 正式切换

老桌面若已有其他目标的「知己」快捷方式，安装器会报告冲突。先备份、验证真实资料、取得用户授权，再归档旧快捷方式并创建新入口。旧安装和独立备份需保留至正式验收完成。当前资料保护演练及缺失原件仍以本机私人报告为准，勿提交个人资料。

发布负责人可在 PowerShell 7 中运行 windows/prepare-release.ps1 校验签名、包摘要及验收提交。显式传入 -CreateDraft 时才创建 GitHub 草稿，公开发布需由负责人确认。

## 计时数据与迁移

- 旧任务整数 ID、截止时间、优先级和笔记关联继续使用。timer_task 为存量及新增任务分配稳定的 128 位随机标识，并保存独立的计划与提醒时间。升级现有有任务表但尚无计时表的资料库时先制作 SQLite 快照；新安装流程另有整库和原件 ZIP。
- timer_run 记录每次执行；局部唯一索引限制整个资料库的活动执行数。timer_interval 记录半开工作/暂停区间。timer_event 保存操作 UUID、更正前后、业务生效及持久化时间。完成任务、结束计时及到期事件在同一事务中写入。
- Windows 运行中采用包含休眠的 GetTickCount64，同一次开机可通过 boot identifier 与 timer_clock 持久化锚点恢复，避免手工改墙钟直接增加工时。跨重启按持久日期边界补记。断电跨重启同时手改系统时钟的真实经过时间无法独立还原，须核对执行历史并纠正。
- 到时策略可为结束、完成、继续。到时通知与实际数据库写入分别记录；错过的提醒可补记。程序停机不能在当时通知。后台服务在 Windows 调度系统声音，网页用用户交互解锁的 Web Audio。锁屏音量、勿扰、睡眠中准时唤醒没有实机保证。
- 统计按本机时区把工作区间切分至各自然日，周一为周起点。历史时区变更后会按当前时区重新分日。更正只能修改已结束执行的已闭合时段，不能引入负值、未来值或与其他时段重叠。
