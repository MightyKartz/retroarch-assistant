## 4.4.0 · 全新「翡翠画廊」界面与 MTP / 文件传输性能优化

- **全新统一深浅双主题界面（翡翠画廊）**：
  - 移除旧版多风格冗余样式，统一提供深色、浅色与跟随系统三种高质感外观。
  - 精简顶栏与无边框概览头：主操作「扫描」「文件」「一键补全」与「更多工具」直达，3 列无边框主机画廊卡片聚焦 3 封面扇形展示。
  - 启动页将「掌机连接状态」置顶并去重刷新入口，设置弹窗遵循 macOS 规范（原生桌面窗口隐藏本地服务退出按钮），详情页支持桌面端左右并排换封面对比。
  - 重构游戏文件页：返回按钮移至标题左侧、上级目录改用 `↑` 箭头、工具栏改为清晰短动词按钮（选择 / 全选 / 完成 / 添加游戏），并优化全行多选与文件列表自适应高度。
- **MTP 掌机读取、封面加载与大文件传输加速**：
  - 概览阶段仅扫描 `Named_Boxarts` 封面目录并复用 MTP 对象 ID 缓存，大幅减少 USB 枚举往返次数。
  - 优化封面预加载与本地持久化缓存策略，首次进入与切回主机更流畅；大文件 MTP 上传跳过冗余前置校验并修复进度与体积显示。
- 延续 4.3.1 的三端默认 RetroArch 目录自动检测与 4.3.0 的 Linux / Steam Deck 桌面版 AppImage。

请先退出 RetroArch 再确认写入修改。Steam Deck 用户切到桌面模式并勾选可执行权限后即可双击启动。

## 4.4.0 · Emerald Gallery Redesign & Faster MTP / File Transfers

- **Unified Dark & Light UI (Emerald Gallery)**:
  - Replaced legacy multi-style themes with a single refined dark, light, and system-following theme.
  - Streamlined the top bar and borderless library header with direct Scan, Files, Complete, and More tools actions, alongside 3-column borderless console showcase cards.
  - Promoted handheld connection status to the top of the welcome screen with a single refresh control, aligned Settings with macOS conventions (hiding the local-service quit button in native desktop windows), and enabled desktop side-by-side artwork comparison.
  - Refined the Game Files workspace with left-aligned back navigation, upward parent-directory icon, clear short-verb controls (Select / Select all / Done / Add games), full-row multi-select, and full-height table layout.
- **Faster MTP Reading, Cover Loading & Transfers**:
  - Limited MTP overview scans to `Named_Boxarts` and cached object IDs across listings/reads to cut USB round-trips.
  - Improved cover eager loading and caching, and skipped redundant upfront SHA-256 hashing on large new MTP uploads while fixing transfer size/progress reporting.
- Includes 4.3.1 cross-platform RetroArch auto-detection and 4.3.0 Linux / Steam Deck desktop AppImage support.

Close RetroArch before applying changes. On Steam Deck, mark the AppImage executable in Desktop Mode and double-click to launch.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux / Steam Deck 提供桌面 AppImage 与命令行包。

Windows / macOS / Linux 桌面安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux / Steam Deck has both a desktop AppImage and a CLI archive.

Windows, macOS, and Linux desktop packages bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
