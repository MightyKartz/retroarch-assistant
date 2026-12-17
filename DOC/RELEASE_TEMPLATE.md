## 4.1.2 · 修复整合包补全与游戏列表识别

- 修复部分自定义列表显示缺封面，一键补全却提示无需处理的问题。支持 `15-FC`、`04-SFC Hack`、`GBAhack` 等命名，保留原有分类。需要确认游戏身份、图库查询失败和已补全会分别提示。
- 扫描可修复已有条目的启动路径、平台和核心关联，即使没有新增游戏也能预览并确认更新。遇到同名文件或平台冲突时会提示核对。
- 更新已有列表前会在电脑上保存备份。再次扫描可恢复上一次更新前的列表，恢复不会撤销图片下载。

请先退出 RetroArch，再扫描并确认更新。通过模拟设备和临时目录测试了 Switch、Android 文件传输和读卡器场景，尚未进行真机启动验证。Android 私有目录中的核心安装状态需在设备上确认。

## 4.1.2 · Custom playlist and artwork fixes

- Artwork completion now recognizes collection names such as `15-FC`, `04-SFC Hack` and `GBAhack` while keeping categories separate. Messages distinguish unconfirmed games, failed gallery lookups and completed collections.
- Review and repair launch paths, platform links and core associations even when no games were added. Ambiguous matches are flagged for review.
- Existing playlists are backed up on your computer before scan updates. Scan again to restore the previous list. Downloaded artwork is kept.

Close RetroArch before applying changes. Tests used simulated devices and temporary directories for Switch, Android MTP and SD cards. Launching games on physical devices remains unverified. Check Android core installation on the device.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux 提供命令行包。

Windows / macOS 安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux has a CLI archive.

Windows and macOS bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
