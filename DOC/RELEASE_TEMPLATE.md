## 4.4.1 · MTP / 封面缓存修复、翡翠画廊细节打磨与代码瘦身

- **MTP 与封面缓存可靠性 / 性能修复**：
  - 修复单图替换及全局失效后 `thumb_cache` 磁盘缓存未清理的问题，补充 `rom_target` 别名与伴生图片路径失效，以及远程图片重命名/删除/复制/添加后的自动失效。
  - 加固磁盘缓存并发锁、定期淘汰、临时文件失败清理、读前代数快照防旧图回写污染与 ADB 预览 12 MiB 上限，并缓存允许读取的本地根目录列表。
  - 修复 `mtp_runtime.read()` 写反的 `.lpl` 缓存条件（写前核验恒走 `resolve()`，避免读到过期对象 ID），并将 `upload_file()` 的快速校验限定为仅对未指定期望哈希的新上传生效，保留 CHD / ROM 替换的完整 SHA-256 回读校验。
  - 修复远程文件复制重复计算哈希与进度条提前到 100% 的问题；macOS 首页设备发现同步启用轻量 `discovery=True`，总览读取统一只扫描 `Named_Boxarts`。
  - 修复 `mtp_rpc.Client.close()` 与并发 HTTP 读取的同步、`libmtp` C 节点/序列号内存安全释放、任务上下文锁与裁剪、SQLite 连接关闭、非法 JSON 错误响应及 SSE 断连异常捕获。
- **「翡翠画廊」UI/UX 与无障碍改进**：
  - 品牌图标更新为翡翠绿渐变并移除覆盖它的旧蓝色内联 favicon；清除残留蓝色样式与未定义变量 `--surface-subtle`。
  - 优化浅色模式 WCAG AA 对比度（主按钮、琥珀徽章、侧边栏激活项与次要文本），消除输入框双层焦点框并统一键盘焦点环。
  - 修复窄屏（`<=560px`）顶栏右侧按钮溢出及文件列表嵌套滚动；补齐内置文件选择器缺失的 `#file` 图标。
  - 高风险弹窗底部主/次操作改为「图标 + 可见文字」并美化本地图片上传控件与 CHD 统计卡片；底部通知互斥显示并修复定时器竞态与语言切换残留；补全弹窗关闭焦点恢复、搜索面板 combobox 无障碍属性与文件重命名/覆盖冲突提示语义。
  - 消除顶栏与列表多余重绘，收敛全局 `MutationObserver`，补齐操作历史页英文与多处未国际化提示。
- **冗余清理与打包加固**：
  - 清理前后端死代码、16 个模块的未使用导入、废弃 CSS 规则与重复变量，去重并裁剪 `UI_EN` 冗余键；抽取公共 `openJobEventStream()` 与残留文件收集辅助函数。
  - 加固 `check_ui_js.py`、`desktop.spec`、`package_desktop.py` 自动过滤 ExFAT `._*` AppleDouble 文件，并为 `prepare_adb.py` 增加 SHA256 标记避免重复下载。

请先退出 RetroArch 再确认写入修改。Steam Deck 用户切到桌面模式并勾选可执行权限后即可双击启动。

## 4.4.1 · MTP / Artwork Cache Fixes, Emerald Gallery Polish & Code Cleanup

- **MTP & Artwork Cache Reliability / Performance Fixes**:
  - Fixed stale disk `thumb_cache` entries after single-artwork edits and full invalidations, covering `rom_target` aliases, companion images, and remote image rename/delete/copy/add operations.
  - Hardened disk cache locking, periodic eviction, `.tmp-*` failure cleanup, generation snapshots against stale write-back poisoning, `_allowed_preview_roots` caching, and a 12 MiB ADB preview read cap.
  - Fixed the inverted `.lpl` cache condition in `mtp_runtime.read()` so uncached write-verification reads always call `resolve()`, and restricted fast upload verification in `upload_file()` to `expected=None` so CHD/ROM replacement uploads always verify SHA-256 read-backs.
  - Fixed remote copy progress jumping to 100% before upload and redundant full-file hashing; enabled `discovery=True` on macOS and restricted overview artwork scans to `Named_Boxarts` across all transports.
  - Synchronized `mtp_rpc.Client.close()` against concurrent HTTP reads, hardened `libmtp` C-node/serial cleanup on malformed UTF-8, added locked/bounded `JobManager` context helpers, ensured SQLite closing, fixed JSON error encoding in `api_config.py`, and caught socket errors across SSE writes.
- **Emerald Gallery UI/UX & Accessibility Refinements**:
  - Updated `brand.svg` to the Emerald Gallery palette and removed the duplicate blue inline favicon; replaced undefined `--surface-subtle` and remaining blue accents.
  - Improved light-mode WCAG AA contrast (primary buttons, amber pills, active sidebar tab, and quiet labels), eliminated double input focus boxes, and unified keyboard focus rings.
  - Fixed narrow-viewport (`<=560px`) topbar overflow and nested scrolling in Game Files; added the missing `#file` icon for the built-in file picker.
  - Added clear text labels to high-stakes dialog footer buttons, styled the local artwork file picker and CHD summary card, prevented overlapping bottom toasts, fixed timer races and stale language toasts, restored focus on dialog close, added combobox ARIA attributes to the search palette, and clarified rename selection and Skip existing conflict copy.
  - Reduced redundant topbar/list re-renders, scoped the global `MutationObserver`, and completed English translations for operation history and status messages.
- **Cleanup & ExFAT Packaging Hardening**:
  - Removed dead Python/JS/CSS code, unused imports across 16 Python modules, unused CSS tokens, and duplicate/unused `UI_EN` keys; added shared `openJobEventStream()` and `_collect_leftovers()` helpers.
  - Filtered ExFAT `._*` AppleDouble files automatically in `check_ui_js.py`, `desktop.spec`, and `package_desktop.py`, and added a checksum marker in `prepare_adb.py` to skip redundant downloads.

Close RetroArch before applying changes. On Steam Deck, mark the AppImage executable in Desktop Mode and double-click to launch.

## 下载与使用

从附件选择对应系统和架构的安装包。Windows 提供安装版和便携版，macOS 提供 Apple Silicon 和 Intel DMG，Linux / Steam Deck 提供桌面 AppImage 与命令行包。

Windows / macOS / Linux 桌面安装包内置 ADB，macOS 包也内置 MTP 运行库。当前自动构建没有发行证书签名，macOS 未公证。连接方式、安装和使用说明见项目首页。旧 PLCN 用户请在首次启动前执行一次性配置迁移。

[项目首页](https://github.com/MightyKartz/retroarch-assistant#readme) · [迁移说明](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)

## Downloads and setup

Choose the attachment for your OS and architecture. Windows has installer and portable packages, macOS has separate Apple Silicon and Intel DMGs, and Linux / Steam Deck has both a desktop AppImage and a CLI archive.

Windows, macOS, and Linux desktop packages bundle ADB. The macOS app also bundles the MTP runtime. CI builds lack distribution signing, and macOS builds are not notarized. See the project homepage for setup and connection instructions. If upgrading from PLCN, migrate your profile before the first launch.

[Project homepage](https://github.com/MightyKartz/retroarch-assistant/blob/main/README_EN.md) · [Profile migration](https://github.com/MightyKartz/retroarch-assistant/blob/main/DOC/MIGRATION.md)
