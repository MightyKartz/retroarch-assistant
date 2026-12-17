"""Resolve playlist shorthand for lookup only. RetroArch paths keep the original name."""
from pathlib import Path
import re


PLAYLIST_ALIASES = {
    'fbneo': 'FBNeo - Arcade Games',
    'nes': 'Nintendo - Nintendo Entertainment System', 'fc': 'Nintendo - Nintendo Entertainment System',
    'snes': 'Nintendo - Super Nintendo Entertainment System', 'sfc': 'Nintendo - Super Nintendo Entertainment System',
    'gb': 'Nintendo - Game Boy', 'gbc': 'Nintendo - Game Boy Color', 'gba': 'Nintendo - Game Boy Advance',
    'md': 'Sega - Mega Drive - Genesis', 'genesis': 'Sega - Mega Drive - Genesis', 'megadrive': 'Sega - Mega Drive - Genesis',
}


def catalog_system(system, source=None):
    # Match whole collection names like 03-FC Hack and GBAhack. Never strip
    # edition or hack markers from the individual game title.
    match = re.fullmatch(r'(?:\d+[-_ ]+)?([a-z]+?)(?:[-_ ]*hacks?)?', system.strip().casefold())
    if not match:
        return system
    platform = PLAYLIST_ALIASES.get(match[1])
    if not platform or (source and (Path(source) / (system + '.csv')).is_file()):
        return system
    return platform
