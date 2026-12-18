"""Resolve playlist shorthand for lookup only. RetroArch paths keep the original name."""
from pathlib import Path
import re


PLAYLIST_ALIASES = {
    'ss': 'Sega - Saturn', 'saturn': 'Sega - Saturn', 'ps': 'Sony - PlayStation', 'ps1': 'Sony - PlayStation', 'psx': 'Sony - PlayStation',
    'mame': 'MAME',
    'n64': 'Nintendo - Nintendo 64', 'nintendo64': 'Nintendo - Nintendo 64',
    'nds': 'Nintendo - Nintendo DS', 'ds': 'Nintendo - Nintendo DS',
    'gc': 'Nintendo - GameCube', 'ngc': 'Nintendo - GameCube', 'gamecube': 'Nintendo - GameCube',
    'wii': 'Nintendo - Wii',
    'vb': 'Nintendo - Virtual Boy', 'virtualboy': 'Nintendo - Virtual Boy',
    'pce': 'NEC - PC Engine - TurboGrafx 16', 'pcengine': 'NEC - PC Engine - TurboGrafx 16', 'tg16': 'NEC - PC Engine - TurboGrafx 16',
    'pce-cd': 'NEC - PC Engine CD - TurboGrafx-CD', 'pcecd': 'NEC - PC Engine CD - TurboGrafx-CD',
    'tgcd': 'NEC - PC Engine CD - TurboGrafx-CD', 'tg-cd': 'NEC - PC Engine CD - TurboGrafx-CD',
    'pcfx': 'NEC - PC-FX',
    'dc': 'Sega - Dreamcast', 'dreamcast': 'Sega - Dreamcast',
    'segacd': 'Sega - Mega-CD - Sega CD', 'megacd': 'Sega - Mega-CD - Sega CD', 'mega-cd': 'Sega - Mega-CD - Sega CD',
    'sega-cd': 'Sega - Mega-CD - Sega CD', 'scd': 'Sega - Mega-CD - Sega CD',
    '32x': 'Sega - 32X', 'sega32x': 'Sega - 32X',
    'gg': 'Sega - Game Gear', 'gamegear': 'Sega - Game Gear',
    'sms': 'Sega - Master System - Mark III', 'mastersystem': 'Sega - Master System - Mark III',
    'psp': 'Sony - PlayStation Portable',
    'ngp': 'SNK - Neo Geo Pocket', 'ngpc': 'SNK - Neo Geo Pocket - Color', 'neogeopocket': 'SNK - Neo Geo Pocket - Color',
    'neogeocd': 'SNK - Neo Geo CD', 'ngcd': 'SNK - Neo Geo CD',
    'ws': 'Bandai - WonderSwan', 'wsc': 'Bandai - WonderSwan - Color', 'wswan': 'Bandai - WonderSwan - Color', 'wonderswan': 'Bandai - WonderSwan - Color',
    'lynx': 'Atari - Lynx', 'atarilynx': 'Atari - Lynx',
    'a7800': 'Atari - 7800', '7800': 'Atari - 7800', 'atari7800': 'Atari - 7800',
    'a2600': 'Atari - 2600', '2600': 'Atari - 2600', 'atari2600': 'Atari - 2600', 'vcs': 'Atari - 2600',
    'fba': 'FBNeo - Arcade Games', 'fbalpha': 'FBNeo - Arcade Games', 'neogeo': 'FBNeo - Arcade Games',
    'arcade': 'FBNeo - Arcade Games', 'cps1': 'FBNeo - Arcade Games', 'cps2': 'FBNeo - Arcade Games', 'cps3': 'FBNeo - Arcade Games',
    'msx': 'Microsoft - MSX2', 'msx2': 'Microsoft - MSX2',
    'pc98': 'NEC - PC-98', 'pc-98': 'NEC - PC-98',
    'dos': 'DOS', 'msdos': 'DOS', 'ms-dos': 'DOS',
    '红白机': 'Nintendo - Nintendo Entertainment System', '任天堂红白机': 'Nintendo - Nintendo Entertainment System',
    '超级任天堂': 'Nintendo - Super Nintendo Entertainment System', '超任': 'Nintendo - Super Nintendo Entertainment System',
    '街机': 'FBNeo - Arcade Games', '世嘉土星': 'Sega - Saturn', '土星': 'Sega - Saturn',
    '世嘉md': 'Sega - Mega Drive - Genesis', 'playstation': 'Sony - PlayStation',
    'gameboy': 'Nintendo - Game Boy', 'gameboycolor': 'Nintendo - Game Boy Color',
    'gameboyadvance': 'Nintendo - Game Boy Advance', 'snes9x': 'Nintendo - Super Nintendo Entertainment System',
    'famicom': 'Nintendo - Nintendo Entertainment System', 'superfamicom': 'Nintendo - Super Nintendo Entertainment System',
    'fbneo': 'FBNeo - Arcade Games',
    'nes': 'Nintendo - Nintendo Entertainment System', 'fc': 'Nintendo - Nintendo Entertainment System',
    'snes': 'Nintendo - Super Nintendo Entertainment System', 'sfc': 'Nintendo - Super Nintendo Entertainment System',
    'gb': 'Nintendo - Game Boy', 'gbc': 'Nintendo - Game Boy Color', 'gba': 'Nintendo - Game Boy Advance',
    'md': 'Sega - Mega Drive - Genesis', 'genesis': 'Sega - Mega Drive - Genesis', 'megadrive': 'Sega - Mega Drive - Genesis',
}


def catalog_system(system, source=None):
    # Match whole collection names like 03-FC Hack and GBAhack. Never strip
    # edition or hack markers from the individual game title.
    match = re.fullmatch(r'(?:\d+[-_.、 ]+)?([\w -]+?)(?:[-_ ]*hacks?)?', system.strip().casefold())
    if not match:
        return system
    platform = PLAYLIST_ALIASES.get(match[1]) or PLAYLIST_ALIASES.get(re.sub(r'[-_ ]', '', match[1]))
    if not platform or (source and (Path(source) / (system + '.csv')).is_file()):
        return system
    return platform
