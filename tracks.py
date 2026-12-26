#!/usr/bin/env python3
"""Названия и форматы дорожек из заголовка MKV.

Плеер телевизора отдаёт только язык и кодек, а имена студий («LostFilm», «Кубик в кубе»)
лежат в самом файле. Читаем их сами, без ffmpeg: заголовок занимает несколько килобайт.

    python3 tracks.py файл.mkv   # показать дорожки
"""
import io
import sys
from pathlib import Path

SEGMENT, TRACKS, CLUSTER, ENTRY = 0x18538067, 0x1654AE6B, 0x1F43B675, 0xAE
AUDIO, CHANNELS = 0xE1, 0x9F
TYPE, CODEC, NAME, LANG, LANG_BCP47 = 0x83, 0x86, 0x536E, 0x22B59C, 0x22B59D
MAX_TRACKS_SIZE = 16 << 20  # в разумном файле — килобайты; больше бывает только у битого

CODECS = {
    'A_AC3': 'AC3', 'A_EAC3': 'E-AC3', 'A_AAC': 'AAC', 'A_DTS': 'DTS', 'A_TRUEHD': 'TrueHD', 'A_FLAC': 'FLAC',
    'A_OPUS': 'Opus', 'A_VORBIS': 'Vorbis', 'A_MPEG/L3': 'MP3', 'A_MPEG/L2': 'MP2', 'A_PCM': 'PCM',
    'S_TEXT/UTF8': 'SRT', 'S_TEXT/ASS': 'ASS', 'S_TEXT/SSA': 'SSA', 'S_HDMV/PGS': 'PGS', 'S_VOBSUB': 'VobSub',
}


def _vint(f, keep_marker=False):
    """Число переменной длины EBML. None — неизвестный размер."""
    first = f.read(1)
    if not first or not first[0]:
        raise ValueError('не похоже на MKV')
    n = 9 - first[0].bit_length()
    raw = first + f.read(n - 1)
    if len(raw) < n:
        raise ValueError('файл обрывается')
    v = int.from_bytes(raw, 'big')
    if keep_marker:
        return v
    v &= (1 << 7 * n) - 1
    return None if v == (1 << 7 * n) - 1 else v


def _children(data):
    f = io.BytesIO(data)
    while f.tell() < len(data):
        key = _vint(f, True)
        yield key, f.read(_vint(f) or 0)


def _text(b):
    return b.rstrip(b'\0').decode('utf-8', 'replace').strip()


def _codec(raw):
    for prefix, name in CODECS.items():
        if raw.startswith(prefix):
            return name
    return raw.split('_', 1)[-1]


def _entry(data):
    e = dict(_children(data))
    kind = {1: 'VIDEO', 2: 'AUDIO', 17: 'TEXT'}.get(int.from_bytes(e.get(TYPE, b''), 'big'))
    audio = dict(_children(e.get(AUDIO, b'')))
    return {'type': kind, 'codec': _codec(_text(e.get(CODEC, b''))), 'name': _text(e.get(NAME, b'')),
            'lang': _text(e.get(LANG_BCP47) or e.get(LANG, b'eng')),
            'channels': int.from_bytes(audio.get(CHANNELS, b'\1'), 'big') if kind == 'AUDIO' else 0}


def read_tracks(path: Path):
    """Дорожки в порядке файла; пустой список, если это не MKV или заголовок не читается."""
    try:
        with open(path, 'rb') as f:
            while True:
                key, size = _vint(f, True), _vint(f)
                if key == SEGMENT:
                    continue  # заходим внутрь
                if key == CLUSTER or size is None:
                    return []
                if key == TRACKS:
                    if size > MAX_TRACKS_SIZE:
                        return []
                    return [_entry(d) for k, d in _children(f.read(size)) if k == ENTRY]
                f.seek(size, 1)
    except (OSError, ValueError):
        return []


if __name__ == '__main__':
    for arg in sys.argv[1:]:
        print(arg)
        for t in read_tracks(Path(arg)):
            print('  ', t)
