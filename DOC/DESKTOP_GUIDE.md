# RetroArch 助手使用指南

安装包和平台说明见[项目首页](../README.md)。

## 连接与打开游戏库

1. 用 USB 数据线连接 Android 掌机并解锁。macOS 可选择 USB「文件传输」连接 MTP。走 ADB 时需开启 USB 调试并在掌机上授权，部分 Windows 设备还需要厂商驱动。
2. 在首页选择检测到的设备并打开游戏库。如果设备可以读取但没识别到游戏库，使用设备目录选择器指定 RetroArch 的列表位置。连接恢复后可点「重新检测」或「重新连接」。
3. 点击顶部设备名称查看或切换游戏库，也可调整游戏库与图片目录。图片目录留空时由应用探测。电脑本地目录或已挂载的 SD 卡可从设置中的「打开本地目录」进入。

列表里的 Android 启动路径必须指向掌机上 RetroArch 实际读取的位置。使用 MTP 导入或扫描时，须核对传输目录与 Android 启动目录的对应关系，例如存储卡上的 `/storage/卡号/Roms/MD`。遇到未知或冲突的映射，先核对设备上的目录再保存配置并重新预览。

## 管理游戏

- 在主机页按存储位置筛选，切换封面和列表视图，或搜索游戏。详情页提供显示名称、封面及文件操作。
- 已复制到设备的游戏可通过扫描入口查找。预览会列出可导入、跳过及需要核对的条目，确认后才更新列表，已有名称和核心会保留。
- 使用「添加游戏」从电脑复制文件并加入列表。预览确认主机、目录、复制和冲突情况。多选后可以批量移出列表，ROM、封面与存档会保留。
- 「一键补全」处理当前范围内可确认的译名和图片，模糊或冲突的条目留待人工核对。也可打开单个游戏更换封面、截图或标题图，再确认保存。
- 详情里的「更新 ROM」支持指定格式的单文件卡带 ROM。原路径和列表信息保留，校验后直接替换旧文件。如需保留旧版请先自行备份，并在 RetroArch 中确认新版存档兼容性。

写入前退出 RetroArch，以免它在退出时用仍在内存中的列表覆盖修改。如果传输中断，先在任务面板检查已完成项和目标状态，再重新预览。任务取消后已完成的写入会保留。

## 多盘、CHD 和存储整理

| 工具 | 说明 |
| --- | --- |
| 多盘与引用检查 | 先只读检查分组和引用，再按需预览 M3U 盘序、列表更新与存档衔接。[引用检查](DISC_GROUP_INSPECTION.md) · [M3U 操作](M3U_OPERATIONS.md) |
| CHD 转换与回传 | 先创建并验证电脑上的 CHD 副本，再预览回传、替换或清理。保留原盘，直到确认引用、实际启动和换盘结果。[本地转换](CHD_LOCAL_CONVERSION.md) · [回传与恢复](CHD_DEPLOYMENT_AND_RECOVERY.md) |
| 目录整理与 ZIP | 预览复制和冲突，再按需切换引用。先在 RetroArch 中验证目标文件、存档和换盘，再清理原件。[目录整理与恢复](ROM_RELOCATION_AND_RECOVERY.md) · [ZIP 副本](ROM_LAYOUT_AND_ZIP_COPIES.md) |

## 本地数据

| 平台 | 用户数据 | 缓存 |
| --- | --- | --- |
| macOS | `~/Library/Application Support/RetroArchAssistant` | `~/Library/Caches/RetroArchAssistant` |
| Windows | `%LOCALAPPDATA%\RetroArchAssistant` | 数据目录下的 `cache` |
| Linux CLI | `${XDG_DATA_HOME:-$HOME/.local/share}/RetroArchAssistant` | `${XDG_CACHE_HOME:-$HOME/.cache}/RetroArchAssistant` |

设置 `RETROARCH_ASSISTANT_HOME` 可指定独立数据目录。名称库随应用提供，图库查找和下载需要联网。旧 PLCN 用户可按[迁移说明](MIGRATION.md)保留配置和人工规则。数据维护见[名称数据包](DATA_PACKS.md)和 [MAME 名称目录](MAME_NAME_CATALOG.md)，本地构建见[发布指南](RELEASE_GUIDE.md)。
