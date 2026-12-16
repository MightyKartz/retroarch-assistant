"""Build the x64 WPD bridge with the Windows SDK and the static MSVC runtime."""
import os
from pathlib import Path
import subprocess


def main():
    root = Path(__file__).resolve().parents[1]
    out = root / 'build' / 'wpd'
    out.mkdir(parents=True, exist_ok=True)
    where = Path(os.environ['ProgramFiles(x86)']) / 'Microsoft Visual Studio/Installer/vswhere.exe'
    vs = subprocess.check_output([where, '-latest', '-products', '*', '-requires',
        'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath', '-utf8'],
        encoding='utf-8').strip()
    if not vs:
        raise RuntimeError('Install MSVC x64 build tools and the Windows SDK')
    setup = Path(vs) / 'VC/Auxiliary/Build/vcvars64.bat'
    subprocess.run(f'call "{setup}" && cl /nologo /std:c++17 /EHsc /MT /O2 /LD /utf-8 '
                   f'"{root / "src/windows/wpd.cpp"}" /link /OUT:wpd_bridge.dll ole32.lib PortableDeviceGuids.lib',
                   cwd=out, shell=True, check=True)


if __name__ == '__main__':
    main()
