# RetroArch Assistant

[中文](README.md) · **[Download for Windows, macOS, or Linux](https://github.com/MightyKartz/retroarch-assistant/releases/latest)**

A RetroArch game library and handheld management assistant. Scan games, organize playlists, and complete names and artwork in a standalone desktop window. Launch the desktop package with a double click; Python, Node.js and Xcode are not required.

**[New in v4.4.1](https://github.com/MightyKartz/retroarch-assistant/releases/tag/v4.4.1):** Fixed MTP disk thumbnail cache invalidation and concurrency races, inverted `.lpl` read-cache logic, and SHA-256 verification on large replacement uploads; refined Emerald Gallery light-mode WCAG AA contrast, brand icon, narrow topbar layout, toast coordination, and labeled dialog actions; cleaned up redundant code and hardened ExFAT packaging scripts.

The game library now includes a cover grid, a detailed list and a docked game inspector. Select multiple games to complete only their metadata or remove their playlist entries while keeping ROMs, artwork and saves. **Add games** opens an inline source/preview/destination workspace for verified file copies. Display-name edits preserve ROM filenames, core settings and existing artwork. Playlist writes are verified before and after replacement; completed changes are permanent and are not silently rolled back.

## Open a PC pack

Choose **RetroArch on PC** and open the folder containing `retroarch.cfg`. Use **Scan for new games** to compare ROMs with existing playlists. Add a ROM folder if your games are elsewhere. Review new games, missing files and skipped folders. Close RetroArch before applying updates.

To keep your game names, uncheck automatic completion after import and choose **Fill missing covers** in All systems. **Completion history** shows the destination, results by playlist and reasons for incomplete work.

## Features

- System-based game library with real artwork, search and storage filters.
- Incremental scans that preserve existing names and cores and exclude BIOS/support ROMs.
- Name and artwork completion with individual failure details and retry.
- Disc lists, CHD, ROM organization and guarded file operations.

![RetroArch Assistant](DOC/design/retroarch-assistant-desktop-en.png)

## Install

The table shows the current build filenames. Older release assets may use the PLCN prefix.

Download a **Release asset**, not the Source code archive. Public downloads do not require a GitHub account.

| Platform | Asset | Launch |
|---|---|---|
| Windows 10/11 x64 | `RetroArchAssistant-Windows-x64-Setup.exe` | Install, then open from Start |
| Windows portable | `RetroArchAssistant-Windows-x64-Portable.zip` | Extract everything, open `RetroArchAssistant.exe` |
| Apple Silicon Mac | `RetroArchAssistant-macOS-arm64.dmg` | Drag RetroArch Assistant to Applications, then open |
| Intel Mac | `RetroArchAssistant-macOS-x64.dmg` | Same as above |
| Linux x64 desktop | `RetroArchAssistant-Linux-x64.AppImage` | Mark executable (or `chmod +x`), then double-click to launch |
| Linux x64 CLI | `RetroArchAssistant-Linux-x64.tar.gz` | Extract, run `./retroarch-assistant --help` |

The Linux desktop package passed CI build and smoke tests. It has not been tested on Steam Deck hardware.

GitHub-built Windows/macOS packages currently have no distribution certificate signature; macOS builds are not notarized. System security may block first launch. Consult [Apple](https://support.apple.com/102445) or [Microsoft](https://support.microsoft.com/en-us/windows/security/threat-malware-protection/smart-app-control-frequently-asked-questions). Corporate policies and Smart App Control can prevent execution; disabling protection is not recommended.

**USB File Transfer works on Windows and macOS.** Connect a USB data cable, unlock the handheld, swipe down, tap the USB notification and choose File transfer. Windows detects the handheld automatically on the connection screen. Developer options are optional.

For the bundled ADB fallback on Windows, select **Use USB debugging instead**. Both platforms support ADB, which requires USB debugging and confirmation on the handheld. Some Windows devices need vendor drivers. Open local folders and mounted SD cards from Settings.

## Use

1. Open your connected handheld, SD card or local RetroArch library.
2. **Scan new games** to discover supported system folders and review incremental playlist additions.
3. **Add games** to choose computer files, a destination and a system in the inline workspace.
4. Open a card to inspect it or edit its display name. Multi-select games to complete only their metadata or remove their playlist entries.
5. Use Tools for disc inspection, CHD conversion, directory organization and ROM ZIP copies. Review changes before writing and quit RetroArch first.
6. Open the top-right task icon for progress, retry and cancellation. Click the device name for details; Settings provides language and appearance preferences.

Artwork searches prioritize Libretro, with alternate-source previews and local import available. Source and edition hints are shown before confirmation. Writes remove matching raw-disc companion entries such as CUE/BIN, without deleting ROM files or merging editions/discs just because their translated labels match.

Settings and task records remain local. Artwork searches/downloads use the network; ROMs are not uploaded. See [desktop guide](DOC/DESKTOP_GUIDE.md).

## Compatibility

Use the `retroarch-assistant` CLI and `RETROARCH_ASSISTANT_HOME`. Data and cache directories are named `RetroArchAssistant`. Quit the application and perform the one-time [data migration](DOC/MIGRATION.md) to retain settings, manual rules and caches. Previous CLI names, environment variables and runtime directories are no longer supported.

## Development

```sh
python3 -m pip install -r requirements-desktop.txt pytest
python3 src/desktop.py
python3 -m pytest -q
python3 scripts/check_ui_js.py
```

See the [build and release guide](DOC/RELEASE_GUIDE.md) for platform prerequisites, packaging and release checks.

Thanks to [rom-name-cn](https://github.com/yingw/rom-name-cn) and [Libretro](https://www.libretro.com/). ADB notices ship in `platform-tools/NOTICE.txt`.
