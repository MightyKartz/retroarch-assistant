# RetroArch 助手

[English](README_EN.md) · **[下载最新版：Windows / macOS / Linux](https://github.com/MightyKartz/retroarch-assistant/releases/latest)**

RetroArch 游戏库与掌机管理工具。扫描游戏、整理列表、补全资料，管理你的掌机游戏库。双击启动，在独立应用窗口中管理本地、SD 卡或 USB Android 掌机上的游戏库，无需安装 Python、Node.js 或 Xcode。

**[v4.4.1 新增](https://github.com/MightyKartz/retroarch-assistant/releases/tag/v4.4.1)：** 修复 MTP 缩略图磁盘缓存失效与并发竞态、`.lpl` 读取缓存反转与大文件替换校验完整性；打磨「翡翠画廊」浅色模式 WCAG AA 对比度、翡翠绿品牌图标、窄屏顶栏自适应、单条提示协调与弹窗文字按钮；清理前后端冗余代码并加固 ExFAT 打包脚本。

## 打开 PC 整合包

首页选择 **PC 版 RetroArch**，打开包含 `retroarch.cfg` 的目录。助手读取已有列表，再点 **扫描新增游戏** 查找未收录的 ROM。游戏放在别处时点 **添加游戏目录**。核对新增条目、失效路径和跳过原因，退出 RetroArch 后再确认更新。

只缺封面时，取消勾选「导入后补全名称与封面」，回到「全部主机」点 **批量补全封面**。该操作保留列表原名和已有盒封。到 **补全记录** 查看图片目录、各列表结果和图库查询失败等原因。[详细说明](DOC/DESKTOP_GUIDE.md)

## 主要功能

- 按主机浏览游戏，支持封面网格／列表、搜索、存储范围筛选和右侧详情栏。
- 从电脑导入游戏，预览复制内容、重复文件与空间；支持批量移出列表，保留 ROM、封面与存档。
- 增量扫描保留已有名称和核心，排除 BIOS 与内部支持 ROM。
- 补全名称、封面、截图与标题图，展示失败明细并支持重试。
- 提供多盘列表、CHD 转换与 ROM 整理。

![RetroArch 助手](DOC/design/retroarch-assistant-desktop.png)

## 下载与启动

下表列出当前构建的附件名。历史版本可能使用 PLCN 前缀。

请下载 **Release 附件中的安装包**，不要下载 Source code。公开下载无需 GitHub 账号。

| 系统 | 文件 | 启动方式 |
|---|---|---|
| Windows 10/11 x64 | `RetroArchAssistant-Windows-x64-Setup.exe` | 双击安装，从开始菜单打开 |
| Windows 便携版 | `RetroArchAssistant-Windows-x64-Portable.zip` | 完整解压，双击 `RetroArchAssistant.exe` |
| Mac M 系列 | `RetroArchAssistant-macOS-arm64.dmg` | 打开，拖入“应用程序”，启动 RetroArch 助手 |
| Mac Intel | `RetroArchAssistant-macOS-x64.dmg` | 同上 |
| Linux x64（桌面版） | `RetroArchAssistant-Linux-x64.AppImage` | 右键勾选“允许作为程序执行”（或 `chmod +x`），双击启动 |
| Linux x64（命令行） | `RetroArchAssistant-Linux-x64.tar.gz` | 解压，运行 `./retroarch-assistant --help` |

Linux 桌面版已通过自动构建与启动检查；Steam Deck 尚未做实机验证。

**当前 GitHub 自动构建的 macOS / Windows 包未做发行证书签名，macOS 未公证。** 首次打开可能被系统拦截；请先核对下载来源，再按 [Apple 官方说明](https://support.apple.com/102445) 或 [Windows 安全说明](https://support.microsoft.com/en-us/windows/security/threat-malware-protection/smart-app-control-frequently-asked-questions)处理。企业策略或 Smart App Control 可能阻止运行，不建议关闭系统防护。

**Windows 和 macOS 均支持 USB 文件传输。** 连接数据线并解锁掌机，从屏幕顶部下滑，点开 USB 通知，选择「文件传输」。Windows 连接页会自动检测，无需开启开发者选项。

Windows 可点「改用 USB 调试（备用）」切换至内置 ADB，macOS 也保留 ADB。仅使用这种方式时才需要开启 USB 调试并在掌机上信任电脑，部分 Windows 设备还需要厂商驱动。本地目录和已挂载的 SD 卡从设置中打开。

## 使用

1. 打开已连接掌机、存储卡或本地 RetroArch 游戏库。
2. 点击 **扫描掌机游戏** 或 **扫描新增游戏**。核对新增游戏、启动路径、平台和核心的修复预览，退出 RetroArch 后点击 **确认更新**。勾选 **导入后补全名称与封面** 可接着处理新增和修复的条目。
3. 点击 **添加游戏**，在页面内选择电脑来源、目标主机与目录，预览后复制并加入列表。
4. 点击游戏卡片查看详情、编辑显示名称或更换封面；多选后可只补全所选游戏，或预览后移出列表。名称编辑保留 ROM 文件名和核心，并保留原图片。
5. 点击 补全入口处理当前选定的范围。
6. 在“工具”中检查多盘引用、转换 CHD、整理目录或创建 ROM ZIP 副本。写入前退出 RetroArch。
7. 右上角任务图标可查看进度、失败重试、取消与操作记录；点击设备名称查看详情或切换游戏库，设置中可调整语言与外观。

### 整合包和自定义分类

自动扫描支持 Switch、Android 文件传输（MTP）和本地目录或读卡器。它会保留原列表和 ROM 文件，区分 `15-FC`、`03-FC Hack` 等分类。若要恢复上一次更新前的列表，再次扫描并展开 **恢复上次扫描前的列表**。备份保存在电脑应用数据目录的 `scan-backups` 下，仅包含已有列表，恢复不会撤销图片下载或移除新建列表。

同名文件有多个候选、平台冲突或无法确定掌机挂载路径时，请核对提示并使用 **手动指定目录**。Android 的应用私有核心目录无法通过 MTP 验证。若提示核心待确认，请在 RetroArch 中安装或选择对应核心。需要 BIOS 的平台还需在设备上准备好相应文件。

图片优先搜索 Libretro 官方图库；无结果时可选择备用来源或本地图片。备用图片显示来源和版本提示，预览确认后才写入。

同一光盘的 CUE/BIN 等重复入口会在相应写回操作中清理，ROM 文件不会删除。不同光盘和版本不会仅因中文名相同而删除。修改经过写入校验与读回核对；请在写入前退出 RetroArch，避免它用内存中的旧列表覆盖修改。

配置、缓存及任务记录保存在本机。图库搜索和图片下载需要联网，不上传 ROM。更多说明见 [使用指南](DOC/DESKTOP_GUIDE.md)。

## 更名与兼容

使用 `retroarch-assistant` 命令与 `RETROARCH_ASSISTANT_HOME` 环境变量，数据和缓存目录名为 `RetroArchAssistant`。升级前退出应用，然后执行一次迁移，保留配置、人工规则和缓存。旧命令、旧环境变量和旧目录不再作为运行入口。详见 [迁移指南](DOC/MIGRATION.md)。

## 开发

```sh
python3 -m pip install -r requirements-desktop.txt pytest
python3 src/desktop.py
```

```sh
python3 -m pytest -q
python3 scripts/check_ui_js.py
```

本地构建、平台依赖和发布验收见[构建与发布](DOC/RELEASE_GUIDE.md)。

感谢 [rom-name-cn](https://github.com/yingw/rom-name-cn) 与 [Libretro](https://www.libretro.com/)。ADB 的第三方许可随安装包保留在 `platform-tools/NOTICE.txt`。
