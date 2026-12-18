# 知己 Windows 桌面应用与发布操作

## 打开与退出

双击带书本图标的「知己」。窗口由 Windows Forms 与 Microsoft Edge WebView2 承载，同一资料目录只运行一个窗口。重复启动会激活原窗口。设置里的「关于知己」提供软件更新和退出，托盘菜单提供打开、更新和退出。数据备份入口仍在设置的「本地备份」。

关闭窗口前请保存或明确放弃未提交草稿。活动计时可以继续留在托盘，也可以结束计时并退出。默认浏览器仍可访问运行中服务的回环地址。Windows 需要 x64、.NET Framework 和已安装的 WebView2 Evergreen Runtime。构建 SDK 来自 NuGet 的 Microsoft.Web.WebView2 1.0.2903.40，构建脚本核对固定摘要，包内附微软许可与通知。

## 资料位置和回退

程序代际存放于 %LOCALAPPDATA%\Programs\Zhiji-N1\versions。current.txt 指向当前代际。%LOCALAPPDATA%\ZhijiKnowledgeHub\N1 下的 data、config、webview、updates、runtime、logs 和 backups 分别保存资料、偏好、浏览器配置、更新缓存、运行状态、日志和备份。既有自定义附件路径继续使用。

更新锁定启动器与服务，先备份账号、数据库、配置 JSON 和登记的附件原件，然后在副本中迁移。缺少原件、数据库版本过高、SQLite 完整性或外键校验失败都会阻止更新。当前资料版本记录于 schema_migrations。更新时在替换数据库前保留恢复日志与数据库副本；若数据库或版本指针切换时意外中断，下次双击知己会在启动锁和服务锁内恢复原代际与原库。新版本需启动实际 FastAPI 服务、通过 HTTP 健康和 SQLite 检查才能提交安装事务。探测阶段只开放临时回环健康路由，核对资源、内置同步能力及数据库版本，不开启局域网服务、计时处理或过期清理。事务提交后，普通启动不会用旧快照覆盖新笔记。手工恢复请将备份解压到新的隔离资料根，将配置放回 config，对照附件并验证账户后再切换。WebView 的登录会话、界面偏好保留在原用户目录，升级 ZIP 不含整个浏览器配置。普通卸载保留用户目录。

## 构建与签名

使用 Windows x64、CPython 3.13、现有后端依赖及 Vite 生产构建。设置 ZHIJI_WEBVIEW2_NUPKG 为已下载的 Microsoft.Web.WebView2 1.0.2903.40 nupkg 的绝对路径。开发验收执行以下命令（在仓库根目录运行）。

~~~powershell
New-Item -ItemType Directory -Force trial
./windows/build-trial.ps1 -Output trial -Python python -Sdk $env:ZHIJI_WEBVIEW2_NUPKG
python windows/tests/test_upgrade.py trial
~~~

验收包使用独立测试证书。双击安装到 %LOCALAPPDATA%\ZhijiSyncCandidate-版本号，自动化用 --isolated 指向独立目录，合成资料和模拟桌面均保存在该目录内。候选版不访问正式更新源，只接受相应测试证书签名的离线清单。已安装的旧候选版保留原路径，勿将不同版本绑定到同一测试资料库。

构建使用现有依赖并离线编译前端到临时目录。验收时保存 SHA256.txt、dependencies.json、build-info.json 及对应源码提交。build-info.json 记录实际打入包内的前端、后端、桌面、同步及许可清单摘要，安装时复查。该文件用于核对构建和复制结果，不能代替安装包签名。临时私钥仅在构建进程中生成和签名。正式版本必须使用独立保管、可恢复的长期发布私钥，不能用临时签名代替。客户端只包含 DER 发布证书的 SHA-256 指纹。

同步运行依赖由 windows/build.py 的 SYNC 列出，构建时与桌面入口的静态导入核对。windows/tests/test_channels.py 使用本地模拟传输检查候选隔离与依赖范围。可将 ZHIJI_PUBLIC_UPDATE_FIXTURE 指向包含 test.cer 和 v2/zhiji-release.p7m 的合成验收目录补验签名，勿使用包含私钥的材料。windows/tests/test_candidate_upgrade.py 的两个参数分别为已验收的同步 0.3.2 候选安装器与待验候选安装器，只在临时目录验证恢复与重试。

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


## 首次正式发布与轮换

发布负责人在受保护的 Windows 签名工作机运行 enroll-publisher.ps1，选择独立离线介质与本机公钥输出目录。口令在本机安全提示中输入，单独保管。脚本对加密 PFX 执行临时恢复、签名和验证。签名工作机的用户证书库访问权等同于发布权限，请限制登录并离线保存备份。勿将 PFX、口令或私人备份放入仓库。对照第二台机器计算的 DER 公钥指纹，经审核将 64 位摘要写入 windows/publisher.sha256。正式安装器构建要求该文件存在且指纹一致。

计划轮换时，先用旧钥签署一个已通过验收、内置信任新钥的过渡版本，单独保留其离线签名清单和安装包。确认客户端已升级再用新钥签署后续版本。长期离线且错过过渡版本的用户可以先安装旧钥签署的过渡包。密钥遗失时先在隔离签名机从离线 PFX 演练恢复并核对指纹。若备份也遗失或疑似泄露，停止旧渠道发布，经独立渠道核实新安装包身份并由用户重新安装；普通网络清单无权更换客户端信任根。

建议首次正式版本使用 0.3.0，下一次发布用 0.3.1，签名前重新核对现有标签。验收用相同数字的隔离包使用不同证书。正式安装介质面向 x64 Windows，使用系统 .NET Framework 4.8 或更新版本、微软 Evergreen WebView2 Runtime 和随包 Python。缺少 WebView2 时可安装微软 x64 Evergreen Standalone Installer，再离线启动。注册系统卸载入口仅发生于正式安装，隔离演练不改动 Windows 已安装应用列表。初始 EXE 的 Authenticode 身份与客户端后续验证的 CMS 签名需要分别验证。

## 已知缺失附件

首次快照按现存原件计算 SHA-256，记录在 config/attachment-hashes.json 及备份内的 attachment-integrity.json。首次建立基线以前发生的同尺寸损坏需要可信历史备份才能识别。后续同一附件 ID 出现摘要不符时会阻止更新。遇到原件缺失默认终止。有用户逐件确认的历史缺失时，可在个人资料的 config/missing-originals.json 写入确认列表，每项含 attachment（id、record_id、name、size 均须与数据库一致）、reason 和 confirmed_at。确认仅豁免对应缺失原件，备份保留说明及数据库关联。恢复原件后的成功快照会撤销该项豁免。请勿把此私人清单提交 Git。
