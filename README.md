# 知己 · 个人知识管家

知己支持本地笔记、日历与每日回顾、附件、任务计时、历史版本及备份。

## 日常使用

Windows 用户从[正式发行版](https://github.com/Hcici2/ZhijiKnowledgeHub/releases)获取安装程序。安装后双击「知己」，在设置中备份或检查更新。正式资料与开发仓库分开保存，详见 [Windows 使用与恢复](windows/README.md)。

## 开发和候选验证

当前同步进度见[交接页](docs/HANDOFF.md)。[双端候选](docs/ZH-SYNC-003.md)只用于独立测试资料。Android 测试包会保留同包名的旧数据，配对前确认设备测试库只有合成内容。无需另开历史实验面板。

使用已有 Node 24、Python 3.13 和对应模块的锁定依赖。先核对当前环境及测试路径。源码启动脚本 `Start-Zhiji.cmd` 会联网安装依赖、构建并占用端口，不用于日常启动或隔离验证。

|工作目录|使用隔离数据的验证命令|
|---|---|
|`frontend`|`node --test tests/*.test.mjs` 和 `npm run build`|
|`mobile`|`npm test` 和 `npm run build`|
|`preview-backend`|按 requirements.txt 核对解释器依赖，运行 `python -B -m unittest discover -v`|
|`sync_lab`|将同级 preview-backend 加入当前进程 Python 模块路径，指定 ZH_LAB_TEST_IP 为 127.0.0.1，运行 `python -B -m unittest discover -v`。旧库测试需要本地 Git 历史。|

[MIT 许可证](LICENSE)
