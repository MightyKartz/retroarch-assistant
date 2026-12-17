## 4.1.1 · 修复 Switch 补全封面时的「设备正忙」

- 修复通过 USB 文件传输（MTP）补全封面后，游戏列表可能提示「设备正忙」并显示 0 个游戏的问题。补全结束只刷新一次列表，封面和列表按请求顺序读取。
- 批量补图先检查图片目录，减少对缺失图片的重复查询。传输时逐张校验并显示进度，避免整批图片共用一次超时计时。

写入前请退出 RetroArch，传输期间保持 USB 连接。已用模拟设备验证 463 个游戏、1,389 张图片的补全和回读。Windows 连接 Switch 的实机表现仍待验证。

## 4.1.1 · Fix for “device busy” after Switch artwork completion

- Fixed a case where the playlist could show zero games and a busy error after artwork completion over MTP. The app refreshes the list once and processes cover and playlist reads in order.
- Batch completion checks directories first to avoid repeated lookups for missing images. Each image now has its own transfer timeout, verification and progress update.

Close RetroArch before writing and keep USB connected during transfers. A simulated device test completed and verified 1,389 images for 463 games. Testing with a physical Switch connected to Windows is still pending.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux 提供命令行包。

Windows / macOS 安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux has a CLI archive.

Windows and macOS bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
