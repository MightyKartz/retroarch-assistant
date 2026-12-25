"""Build on the host platform; validate the actual architecture and package entry."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from app_version import VERSION as APP_VERSION
from app_brand import ENGLISH_NAME, BINARY_NAME, BUNDLE_NAME


def run(command, **kwargs):
    subprocess.run(command, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--arch', choices=['x64', 'arm64'], required=True)
    parser.add_argument('--skip-build', action='store_true')
    parser.add_argument('--installer', action='store_true')
    args = parser.parse_args()
    actual = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
    if actual != args.arch:
        raise RuntimeError(f'Runner architecture {actual} does not match artifact label {args.arch}')
    os.chdir(Path(__file__).resolve().parents[1])
    if not args.skip_build:
        run([sys.executable, 'scripts/prepare_adb.py'])
        if sys.platform == 'darwin':
            run([sys.executable, 'scripts/prepare_mtp.py'])
        if sys.platform == 'win32':
            run([sys.executable, 'scripts/prepare_wpd.py'])
        run([sys.executable, '-m', 'PyInstaller', '--noconfirm', 'desktop.spec'])
    if sys.platform == 'win32':
        binary = (Path('dist') / BINARY_NAME / (BINARY_NAME + '.exe')).resolve()
    elif sys.platform == 'darwin':
        bundle_path = Path('dist') / BUNDLE_NAME
        for meta in bundle_path.rglob('._*'):
            meta.unlink(missing_ok=True)
        binary = (bundle_path / 'Contents/MacOS' / BINARY_NAME).resolve()
        run(['plutil', '-lint', str(bundle_path / 'Contents/Info.plist')])
        run(['codesign', '--verify', '--deep', '--strict', str(bundle_path)])
    else:
        binary = (Path('dist') / BINARY_NAME / BINARY_NAME).resolve()
    with tempfile.TemporaryDirectory(prefix='plcn-bundle-check-') as temp:
        env = dict(os.environ, RETROARCH_ASSISTANT_HOME=temp)
        run([str(binary), '--self-check'], env=env, cwd=temp, timeout=60)
        assert json.loads((Path(temp) / 'self-check.json').read_text())['ok']
    if sys.platform == 'darwin':
        # APFS staging avoids ExFAT AppleDouble files and inferred DMG formats.
        with tempfile.TemporaryDirectory(prefix='plcn-dmg-') as temporary:
            staging = Path(temporary)
            bundle = staging / BUNDLE_NAME
            run(['ditto', '--noextattr', '--norsrc', str(Path('dist') / BUNDLE_NAME), str(bundle)])
            run(['codesign', '--verify', '--deep', '--strict', str(bundle)])
            (staging / 'Applications').symlink_to('/Applications')
            run(['hdiutil', 'create', '-volname', ENGLISH_NAME, '-srcfolder', str(staging), '-fs', 'HFS+', '-ov', '-format', 'UDZO', f'dist/{BINARY_NAME}-macOS-{args.arch}.dmg'])
    elif sys.platform == 'win32':
        shutil.make_archive(f'dist/{BINARY_NAME}-Windows-{args.arch}-Portable', 'zip', 'dist', BINARY_NAME)
        if args.installer:
            compiler = shutil.which('ISCC') or r'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
            run([compiler, '/DAppVersion=' + APP_VERSION, 'packaging/windows.iss'])
    elif sys.platform == 'linux':
        appimagetool = os.environ.get('APPIMAGETOOL') or shutil.which('appimagetool') or shutil.which('appimagetool-x86_64.AppImage')
        if not appimagetool:
            raise RuntimeError('appimagetool is required to build the Linux AppImage; set APPIMAGETOOL or add it to PATH')
        with tempfile.TemporaryDirectory(prefix='plcn-appimage-') as temporary:
            appdir = Path(temporary) / f'{BINARY_NAME}.AppDir'
            usr_bin = appdir / 'usr' / 'bin'
            shutil.copytree(Path('dist') / BINARY_NAME, usr_bin, symlinks=True)
            icon_source = Path('packaging/icons/app-icon.png')
            shutil.copy2(icon_source, appdir / 'retroarch-assistant.png')
            shutil.copy2(icon_source, appdir / '.DirIcon')
            desktop_entry = '\n'.join([
                '[Desktop Entry]',
                'Type=Application',
                f'Name={ENGLISH_NAME}',
                'Name[zh_CN]=RetroArch 助手',
                'Comment=RetroArch game library and handheld manager',
                'Comment[zh_CN]=RetroArch 游戏库与掌机管理工具',
                f'Exec={BINARY_NAME}',
                'Icon=retroarch-assistant',
                'Categories=Game;Utility;',
                'Terminal=false',
                'StartupWMClass=RetroArchAssistant',
                '',
            ])
            (appdir / 'retroarch-assistant.desktop').write_text(desktop_entry, encoding='utf-8')
            apprun = appdir / 'AppRun'
            apprun.write_text(
                '#!/bin/sh\n'
                'set -e\n'
                'HERE="$(dirname "$(readlink -f "$0")")"\n'
                'export QTWEBENGINE_DISABLE_SANDBOX="${QTWEBENGINE_DISABLE_SANDBOX:-1}"\n'
                f'exec "$HERE/usr/bin/{BINARY_NAME}" "$@"\n',
                encoding='utf-8',
            )
            apprun.chmod(0o755)
            output = Path(f'dist/{BINARY_NAME}-Linux-{args.arch}.AppImage').resolve()
            env = dict(os.environ, ARCH='aarch64' if args.arch == 'arm64' else 'x86_64', APPIMAGE_EXTRACT_AND_RUN='1')
            run([appimagetool, '--no-appstream', str(appdir), str(output)], env=env)
            output.chmod(0o755)


if __name__ == '__main__':
    main()
