## 4.1.0 · Windows 掌机连接

- Windows 默认通过 USB 文件传输管理掌机。解锁掌机，从顶部下滑，点开 USB 通知，选择「文件传输」。无需开启开发者选项。
- 保持连接页打开，插线、选择文件传输或拔线后会自动更新。可选择内部存储或存储卡上的游戏库。
- 保留「改用 USB 调试（备用）」入口和原有的 macOS、Switch、SD 卡及本地目录支持。

写入前请退出 RetroArch。Windows 实体掌机及不同固件的兼容性仍需实机验证。

## 4.1.0 · Windows handheld connections

Windows now defaults to USB File Transfer. Unlock the handheld, swipe down, tap the USB notification and select File transfer. The connection screen updates automatically. USB debugging remains available as a fallback. Close RetroArch before writing. Physical Windows handheld and firmware compatibility still needs device testing.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux 提供命令行包。

Windows / macOS 安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux has a CLI archive.

Windows and macOS bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
