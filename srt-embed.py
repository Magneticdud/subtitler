#!/usr/bin/env python3
#
# srt-embed.py — Embed SRT subtitles into an MP4 video via ffmpeg
# Copyright (C) 2026  Federico
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
"""
srt-embed.py — Embed SRT subtitles into an MP4 video via ffmpeg.

Uso:
    python3 srt-embed.py video.mp4 sottotitoli.srt [-o output.mp4] [--burn]

Default: soft subtitles (mov_text) — attivabili/disattivabili dal player.
Con --burn: hard subtitles — i sottotitoli vengono impressi sul video.
"""

import argparse
import subprocess
import sys
from pathlib import Path


def embed_soft(video: str, srt: str, output: str) -> None:
    """Aggiunge l'SRT come traccia soft (mov_text) nell'MP4."""
    cmd = [
        "ffmpeg", "-y",
        "-i", video,
        "-i", srt,
        "-c", "copy",          # copia video/audio senza ricodifica
        "-c:s", "mov_text",    # codec sottotitoli per MP4
        "-map", "0:v:0",       # mappa video
        "-map", "0:a:0?",      # mappa audio (se presente)
        "-map", "1:s:0",       # mappa sottotitoli
        "-metadata:s:s:0", "language=ita",
        output,
    ]
    _run(cmd, output)


def embed_burn(video: str, srt: str, output: str) -> None:
    """Imprime i sottotitoli direttamente sul video (hard burn)."""
    # ffmpeg richiede path assoluti con caratteri speciali escapati
    srt_abs = str(Path(srt).resolve())
    srt_abs = srt_abs.replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")
    cmd = [
        "ffmpeg", "-y",
        "-i", video,
        "-vf", f"subtitles='{srt_abs}'",
        "-c:v", "libx264", "-crf", "18",  # ricodifica video a qualità alta
        "-c:a", "copy",
        output,
    ]
    _run(cmd, output)


def _run(cmd: list[str], output: str) -> None:
    """Esegue ffmpeg e gestisce gli errori."""
    print(f"🎬 Embedding sottotitoli in: {output}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"❌ ffmpeg error:\n{result.stderr[:800]}")
        sys.exit(1)
    print(f"✅ Fatto: {output}")


def main():
    parser = argparse.ArgumentParser(
        description="Embed SRT subtitles into an MP4 video via ffmpeg.",
    )
    parser.add_argument("video", help="File video MP4 di input")
    parser.add_argument("srt", help="File SRT dei sottotitoli")
    parser.add_argument(
        "-o", "--output",
        default=None,
        help="File video di output (default: video-subbed.mp4)",
    )
    parser.add_argument(
        "--burn",
        action="store_true",
        help="Hard burn: imprime i sottotitoli sul video (altrimenti soft, attivabili dal player)",
    )
    args = parser.parse_args()

    if not Path(args.video).is_file():
        print(f"❌ Video non trovato: {args.video}")
        sys.exit(1)
    if not Path(args.srt).is_file():
        print(f"❌ SRT non trovato: {args.srt}")
        sys.exit(1)

    output = args.output or str(Path(args.video).with_suffix("")) + "-subbed.mp4"

    if args.burn:
        embed_burn(args.video, args.srt, output)
    else:
        embed_soft(args.video, args.srt, output)


if __name__ == "__main__":
    main()
