## 4.2.0 · PC 整合包与批量补封面

- 首页可直接选择 PC 版 RetroArch、USB 掌机或 SD 卡 / 移动硬盘。保留 Windows 文件传输自动检测和备用 USB 调试连接。
- 识别自定义列表和图片目录、旧版六行列表、RZIP v1 及更多机型别名。扫描游戏库内的多层目录，也可添加独立 ROM 目录。预览会列出未收录游戏、失效路径和跳过原因。
- 「批量补全封面」只下载缺失盒封，保留原名。可单独补中文名，也可继续使用一键补全。补全记录可查看图片目录、各列表结果和待确认原因。

请先退出 RetroArch 再确认导入。只想补封面时，取消「导入后补全名称与封面」，再到「全部主机」点「批量补全封面」。图库覆盖和游戏身份匹配会影响补全数量。

## 4.2.0 · PC packs and cover downloads

- Open PC, USB handheld and SD card libraries directly from the home screen.
- Read custom folders, legacy six-line and RZIP v1 playlists. Scan nested or additional ROM folders and review unlisted games, missing paths and skipped items.
- Fill missing covers without renaming games, update Chinese names separately, or use combined completion. Review destinations and per-playlist results in completion history.

Close RetroArch before applying scan updates. To keep names, disable completion after import and choose Fill missing covers in All systems.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux 提供命令行包。

Windows / macOS 安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux has a CLI archive.

Windows and macOS bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
