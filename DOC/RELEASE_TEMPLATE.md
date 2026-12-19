## 4.3.0 · Linux / Steam Deck 桌面版（AppImage）

- 新增 Linux x64 独立桌面窗口安装包（`RetroArchAssistant-Linux-x64.AppImage`），内置 Qt6 WebEngine 与 ADB，Steam Deck 桌面模式及主流 Linux 发行版勾选可执行权限后即可双击启动，无需手动敲命令行或添加到 Steam 库。
- Linux 桌面版支持无图形环境或缺少 WebView 运行时自动回退至默认浏览器启动，保留 `--browser` / `--no-browser` / `--window` 启动参数，并继续提供轻量命令行包（`RetroArchAssistant-Linux-x64.tar.gz`）。
- 延续 4.2.0 的 PC 整合包识别、多层目录扫描、批量补全封面及补全记录等全部能力。

请先退出 RetroArch 再确认写入修改。Steam Deck 用户请在桌面模式打开「本地目录」，定位至 Steam 版或 Flatpak / EmuDeck 的 RetroArch 目录。

## 4.3.0 · Linux / Steam Deck Desktop AppImage

- Added a standalone Linux x64 desktop package (`RetroArchAssistant-Linux-x64.AppImage`) bundling Qt6 WebEngine and ADB. Mark it executable and double-click to launch in Steam Deck Desktop Mode or standard Linux desktops without running terminal commands.
- Automatically falls back to the default browser when a display server or WebView runtime is unavailable (`--browser`, `--no-browser`, and `--window` flags remain supported), alongside the lightweight Linux CLI archive (`RetroArchAssistant-Linux-x64.tar.gz`).
- Includes all 4.2.0 PC library discovery, nested ROM scanning, cover-only completion, and completion history features.

Close RetroArch before applying changes. On Steam Deck, launch in Desktop Mode and open your local RetroArch directory.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux / Steam Deck 提供桌面 AppImage 与命令行包。

Windows / macOS / Linux 桌面安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux / Steam Deck has both a desktop AppImage and a CLI archive.

Windows, macOS, and Linux desktop packages bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
