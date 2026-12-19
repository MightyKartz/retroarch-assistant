# 构建与发布

## 本地桌面构建

在目标系统和架构上使用 Python 3.13。macOS 源码启动和构建使用 `brew install libmtp` 安装依赖。Windows 构建需要 Visual Studio C++ x64 Build Tools 和 Windows SDK，打包脚本自动编译 WPD 桥接库。直接从源码运行 Windows 桌面版前先执行 `python scripts/prepare_wpd.py`。Windows 安装器需要 Inno Setup 6。脚本准备内置 ADB、macOS MTP 运行库和许可文件，并用隔离配置运行自检。

```sh
python -m pip install -r requirements-desktop.txt
python scripts/package_desktop.py --arch arm64
python scripts/smoke_desktop_package.py --dmg dist/RetroArchAssistant-macOS-arm64.dmg
```

Intel Mac 使用 `--arch x64`。Windows 执行 `python scripts/package_desktop.py --arch x64 --installer`，再用 `python scripts/smoke_desktop_package.py --installer dist/RetroArchAssistant-Windows-x64-Setup.exe` 验证。Linux CLI 使用 `python -m PyInstaller --noconfirm retroarch_assistant.spec` 构建。

在 ExFAT 工作区先按 [AGENTS.md](../AGENTS.md) 清理 AppleDouble。构建产物和中间文件位于 `dist/` 和 `build/`。

## 验收与发布草稿

1. 在 [src/app_version.py](../src/app_version.py) 更新版本，或在构建环境提供 `RETROARCH_ASSISTANT_VERSION`。Tag 本身不会改包内版本。
2. 运行 `python -m pytest -q -rs`、`python scripts/check_ui_js.py` 和 `git diff --check`。浏览器测试需要 Chrome / Chromium 和支持 WebSocket 的 Node.js（CI 使用 Node 22），可用 `CHROME_BIN` 指定浏览器。
3. 更新 [发布正文](RELEASE_TEMPLATE.md)。PR 和手动运行 [桌面工作流](../.github/workflows/desktop.yml) 只构建和验收。推送 `v*` 或 `beta[0-9]*` tag 会调起[发布工作流](../.github/workflows/release.yml)，创建预发布草稿。
4. 检查草稿附件、安装、启动、卸载、升级后配置保留及真实设备传输。按已完成的测试记录签名与设备验收范围，再由维护者公开草稿。

| 平台 | 产物 |
| --- | --- |
| Windows x64 | `RetroArchAssistant-Windows-x64-Setup.exe`、`RetroArchAssistant-Windows-x64-Portable.zip` |
| macOS | `RetroArchAssistant-macOS-arm64.dmg`、`RetroArchAssistant-macOS-x64.dmg` |
| Linux x64 | `RetroArchAssistant-Linux-x64.AppImage`、`RetroArchAssistant-Linux-x64.tar.gz` |

CI 的 Windows / macOS 包没有发行证书签名，macOS 未公证。自动验收使用隔离配置，可验证包资源、启动和实例隔离。系统下载限制、真实 USB 设备、Finder 拖放、CHD 换盘及存档衔接需要另行实测。
