"""RetroArch JSON, six-line legacy and chunked RZIP v1 playlists."""
import json
import struct
import zlib

MAGIC = b'#RZIPv\x01#'
FIELDS = ('path', 'label', 'core_path', 'core_name', 'crc32', 'db_name')


class Playlist(dict):
    # Keep storage details out of the fields serialized by RetroArch.
    compressed = False
    legacy = False


def unpack(raw):
    if len(raw) < 20 or not raw.startswith(MAGIC):
        raise ValueError('不支持的 RZIP 版本或文件头损坏')
    size, total = struct.unpack_from('<IQ', raw, 8)
    if not 0 < size <= 64 << 20 or not 0 < total <= 128 << 20:
        raise ValueError('压缩列表大小无效或超过 128 MiB')
    output = bytearray()
    offset = 20
    try:
        while len(output) < total:
            length, = struct.unpack_from('<I', raw, offset)
            offset += 4
            expected = min(size, total - len(output))
            decoder = zlib.decompressobj()
            block = decoder.decompress(raw[offset:offset + length], expected + 1)
            if len(block) != expected or not decoder.eof or decoder.unused_data:
                raise ValueError('压缩列表数据块损坏')
            output.extend(block)
            offset += length
    except (zlib.error, struct.error) as error:
        raise ValueError('压缩列表不完整') from error
    if offset != len(raw):
        raise ValueError('压缩列表长度不符')
    return output


def loads(raw):
    compressed = raw.startswith(b'#RZIP')
    text = (unpack(raw) if compressed else raw).decode('utf-8-sig')
    legacy = not text.lstrip().startswith(('{', '['))
    if legacy:
        lines = text.splitlines()
        if not lines or len(lines) % 6 or any(not path.strip() for path in lines[::6]):
            raise ValueError('无法识别列表，请检查 JSON 或旧版六行格式')
        data = {'items': [dict(zip(FIELDS, lines[i:i+6])) for i in range(0, len(lines), 6)]}
    else:
        data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        raise ValueError('游戏列表必须包含 items 数组')
    if any(not isinstance(item, dict) or any(not isinstance(item.get(k) or '', str)
           for k in FIELDS) for item in data['items']):
        raise ValueError('游戏列表条目无效')
    document = Playlist(data)
    document.compressed, document.legacy = compressed, legacy
    return document


def dumps(document):
    if getattr(document, 'legacy', False) and document['items']:
        lines = [item.get(key) or '' for item in document['items'] for key in FIELDS]
        if any('\n' in field or '\r' in field for field in lines):
            raise ValueError('旧版列表字段不能包含换行')
        content = ('\n'.join(lines) + '\n').encode()
    else:
        content = (json.dumps(document, ensure_ascii=False, indent=2) + '\n').encode()
    if not getattr(document, 'compressed', False):
        return content
    size = 128 * 1024
    output = bytearray(MAGIC + struct.pack('<IQ', size, len(content)))
    for offset in range(0, len(content), size):
        block = zlib.compress(content[offset:offset + size])
        output.extend(struct.pack('<I', len(block)))
        output.extend(block)
    return bytes(output)
