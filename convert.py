#!/usr/bin/env python3
"""Переводит звук DTS и TrueHD в AC3: телевизоры Samsung с 2023 года (Tizen 7) DTS не играют.

Видео, субтитры и остальные дорожки копируются как есть, порядок и названия дорожек сохраняются.
Исходный файл переезжает в media/originals — удали его, когда убедишься, что всё в порядке.

Нужен ffmpeg:  sudo apt install ffmpeg

Запуск:
    python3 convert.py --dry-run   # показать, что будет переведено
    python3 convert.py             # перевести всё (server.py делает это сам в фоне)
"""
import argparse
import json
import os
import shutil
import subprocess
import time
import traceback
from pathlib import Path

from sorter import ROOT, load_config
from tracks import read_tracks

UNSUPPORTED = {'DTS', 'TrueHD'}
PROGRESS_FILE = ROOT / 'data' / 'progress.json'
IN_USE = 600          # файл смотрели меньше 10 минут назад — не подменяем
RESERVE = 10 << 30    # сколько места всегда оставляем на диске


def needs_convert(tracks):
    return any(t['type'] == 'AUDIO' and t['codec'] in UNSUPPORTED for t in tracks)


def layout(tracks):
    """Названия дорожек по типам: приложение сопоставляет их по порядку внутри типа."""
    return {k: [t['name'] for t in tracks if t['type'] == k] for k in ('VIDEO', 'AUDIO', 'TEXT')}


def command(ffmpeg, src, dst, tracks):
    cmd = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src),
           # V — видео без обложек: иначе cover.jpg стал бы второй видеодорожкой
           '-map', '0:V', '-map', '0:a', '-map', '0:s?', '-map', '0:t?', '-c', 'copy']
    for i, t in enumerate(t for t in tracks if t['type'] == 'AUDIO'):
        if t['codec'] in UNSUPPORTED:
            cmd += [f'-c:a:{i}', 'ac3', f'-b:a:{i}', '640k' if t['channels'] > 2 else '256k']
            if t['channels'] > 6:  # в AC3 не больше 5.1
                cmd += [f'-ac:a:{i}', '6']
    return cmd + ['-f', 'matroska', str(dst)]


class Converter:
    def __init__(self, media: Path):
        self.media = media
        self.work = media / 'converting'
        self.originals = media / 'originals'
        self.checked = {}   # путь -> (размер, время), уже проверенные или неудачные
        self.warned = set()

    def warn(self, key, text):
        if key not in self.warned:
            self.warned.add(key)
            print(text)

    def pending(self):
        """Файлы с неподдерживаемым звуком: (путь, дорожки)."""
        for top in ('series', 'movies'):
            for f in sorted((self.media / top).rglob('*.mkv')):
                st = f.stat()
                stamp = (st.st_size, st.st_mtime)
                if self.checked.get(f) == stamp:
                    continue
                tracks = read_tracks(f)
                if needs_convert(tracks):
                    yield f, tracks
                else:
                    self.checked[f] = stamp

    def in_use(self, f: Path):
        # плеер сохраняет позицию каждые 10 секунд, даже на паузе
        try:
            state = json.loads(PROGRESS_FILE.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return False
        return time.time() - state.get(f.relative_to(self.media).as_posix(), {}).get('t', 0) < IN_USE

    def convert(self, f: Path, tracks, ffmpeg):
        st = f.stat()
        self.work.mkdir(exist_ok=True)
        tmp = self.work / f.name
        backup = self.originals / f.relative_to(self.media)
        if backup.exists():
            raise RuntimeError(f'в originals уже есть {backup.name}')
        print(f'Перевожу звук в AC3: {f.name}')
        try:
            r = subprocess.run(command(ffmpeg, f, tmp, tracks), stderr=subprocess.PIPE, text=True, errors='replace')
            if r.returncode:
                raise RuntimeError('ffmpeg: ' + r.stderr.strip()[-500:])
            done = read_tracks(tmp)
            if needs_convert(done) or layout(done) != layout(tracks):
                raise RuntimeError('в результате не те дорожки')
            os.utime(tmp, (st.st_atime, st.st_mtime))  # чтобы не всплыл в «Недавно добавленных»
            while self.in_use(f):
                time.sleep(30)
            backup.parent.mkdir(parents=True, exist_ok=True)
            os.rename(f, backup)
            try:
                os.rename(tmp, f)
            except OSError:
                os.rename(backup, f)
                raise
        finally:
            if tmp.exists():
                tmp.unlink()
        print(f'Готово: {f.name}')

    def run_once(self):
        for f, tracks in self.pending():
            ffmpeg = shutil.which('ffmpeg')
            if not ffmpeg:
                return self.warn('ffmpeg', 'Есть видео со звуком DTS, на новых Samsung оно будет без звука. '
                                 'Чтобы сервер перевёл его в AC3, поставь ffmpeg: sudo apt install ffmpeg')
            st = f.stat()
            if shutil.disk_usage(self.media).free < st.st_size + RESERVE:
                self.warn(f, f'Мало места, звук не переведён: {f.name}. Можно очистить {self.originals}')
                continue
            try:
                self.convert(f, tracks, ffmpeg)
            except (OSError, RuntimeError) as e:
                # до перезапуска больше не пробуем, чтобы не гонять ffmpeg по кругу
                self.checked[f] = (st.st_size, st.st_mtime)
                print(f'  ! не удалось перевести звук в {f.name}: {e}')

    def run(self):
        while True:
            try:
                self.run_once()
            except Exception:
                traceback.print_exc()
            time.sleep(60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true', help='только показать список')
    a = ap.parse_args()
    c = Converter(load_config()['media_dir'])
    if a.dry_run:
        for f, tracks in c.pending():
            n = sum(t['codec'] in UNSUPPORTED for t in tracks)
            print(f'{f.relative_to(c.media)}: дорожек без звука на ТВ — {n}')
    else:
        c.run_once()


if __name__ == '__main__':
    main()
