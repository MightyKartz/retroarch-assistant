## 4.3.1 · 自动检测三端默认 RetroArch 目录

- 补齐 Windows、macOS 和 Linux / Steam Deck 常见默认安装路径的自动检测，打开应用即可直接识别，无需手动翻找目录：
  - Windows：新增 `%APPDATA%\RetroArch`、`%ProgramFiles(x86)%\Steam\steamapps\common\RetroArch`、`%ProgramFiles%\Steam\steamapps\common\RetroArch` 及各盘符 `SteamLibrary\steamapps\common\RetroArch`。
  - macOS：新增 `~/Library/Application Support/Steam/steamapps/common/RetroArch`。
  - Linux / Steam Deck：新增 Flatpak / EmuDeck（`~/.var/app/org.libretro.RetroArch/config/retroarch`）、Steam（`~/.local/share/Steam/steamapps/common/RetroArch`、`~/.steam/steam/steamapps/common/RetroArch`）及挂载盘 `steamapps/common/RetroArch`。
- 补充对应跨平台默认路径的单元测试。
- 延续 4.3.0 的 Linux / Steam Deck 桌面版（`RetroArchAssistant-Linux-x64.AppImage`）及 4.2.0 全部功能。

请先退出 RetroArch 再确认写入修改。Steam Deck 用户切到桌面模式并勾选可执行权限后即可双击启动。

## 4.3.1 · Improved RetroArch Auto-Detection

- Added automatic discovery for common default RetroArch install locations across Windows, macOS, and Linux / Steam Deck:
  - Windows: `%APPDATA%\RetroArch`, `%ProgramFiles(x86)%\Steam\steamapps\common\RetroArch`, `%ProgramFiles%\Steam\steamapps\common\RetroArch`, and `SteamLibrary\steamapps\common\RetroArch` on detected drives.
  - macOS: `~/Library/Application Support/Steam/steamapps/common/RetroArch`.
  - Linux / Steam Deck: Flatpak / EmuDeck (`~/.var/app/org.libretro.RetroArch/config/retroarch`), Steam (`~/.local/share/Steam/steamapps/common/RetroArch`, `~/.steam/steam/steamapps/common/RetroArch`), and mounted `steamapps/common/RetroArch` libraries.
- Added unit tests covering all newly added cross-platform candidate paths.
- Includes the 4.3.0 Linux / Steam Deck desktop AppImage (`RetroArchAssistant-Linux-x64.AppImage`) and all 4.2.0 features.

Close RetroArch before applying changes. On Steam Deck, mark the AppImage executable in Desktop Mode and double-click to launch.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux / Steam Deck 提供桌面 AppImage 与命令行包。

Windows / macOS / Linux 桌面安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux / Steam Deck has both a desktop AppImage and a CLI archive.

Windows, macOS, and Linux desktop packages bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
