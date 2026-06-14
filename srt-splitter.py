#!/usr/bin/env python3
#
# srt-splitter.py — Splitta i blocchi SRT troppo lunghi in sottoblocchi
# più leggibili, ai confini di frase naturale.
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
srt-splitter.py — Splitta i blocchi SRT troppo lunghi ai confini di frase.

Uso:
    python3 srt-splitter.py input.srt [--output output.srt] [--max-duration 10]

Un blocco SRT che dura più di --max-duration secondi viene diviso in
sottoblocchi. La divisione cerca i confini naturali in questo ordine:
1. Fine frase: . ! ? seguiti da spazio e maiuscola (o fine testo)
2. Virgole / punto e virgola
3. A metà parole (ultima risorsa)
"""

import argparse
import re
import sys
from pathlib import Path


def parse_srt(text: str) -> list[dict]:
    """
    Legge un file SRT e restituisce una lista di blocchi.
    Ogni blocco: { "index": int, "start": str, "end": str, "start_s": float, "end_s": float, "text": str }
    """
    blocks = []
    # Regex per catturare un blocco SRT
    pattern = re.compile(
        r"(\d+)\n"
        r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})\n"
        r"((?:.+\n?)+)",
        re.MULTILINE,
    )

    for match in pattern.finditer(text):
        index = int(match.group(1))
        start_ts = match.group(2)
        end_ts = match.group(3)
        block_text = match.group(4).strip()
        blocks.append({
            "index": index,
            "start": start_ts,
            "end": end_ts,
            "start_s": srt_to_seconds(start_ts),
            "end_s": srt_to_seconds(end_ts),
            "text": block_text,
        })

    return blocks


def srt_to_seconds(ts: str) -> float:
    """Converte HH:MM:SS,mmm in secondi float."""
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def seconds_to_srt(total_seconds: float) -> str:
    """Converte secondi float in HH:MM:SS,mmm."""
    hours = int(total_seconds // 3600)
    minutes = int((total_seconds % 3600) // 60)
    seconds = int(total_seconds % 60)
    millis = round((total_seconds - int(total_seconds)) * 1000)
    millis = max(0, min(999, millis))  # clamp per sicurezza
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def find_split_points(text: str, min_parts: int) -> list[int]:
    """
    Trova i punti di taglio nel testo, nell'ordine di priorità:
    1. . ! ? seguiti da spazio + maiuscola (fine frase)
    2. , ; seguiti da spazio (clausole)

    Se non trova abbastanza punti di taglio, restituisce quelli che ha —
    meglio pochi split puliti che tanti spezzati male. Non fa mai
    word-splitting (taglio a metà frase senza punteggiatura).

    Restituisce una lista di indici (posizioni nel testo) dove tagliare.
    """
    # Priorità 1: fine frase
    sentence_end = re.compile(r"[.!?]\s+(?=[A-ZÀ-Ü])")
    cuts = _find_cuts_by_pattern(text, sentence_end, min_parts)
    if cuts:
        return cuts

    # Priorità 2: virgole / punto e virgola
    clause_end = re.compile(r"[,;]\s+")
    cuts = _find_cuts_by_pattern(text, clause_end, min_parts)
    return cuts  # può essere vuota — in quel caso non si splitta


def _find_cuts_by_pattern(text: str, pattern: re.Pattern, min_parts: int) -> list[int]:
    """
    Trova punti di taglio nel testo che corrispondono al pattern.
    Seleziona quelli meglio distribuiti per ottenere ~min_parts parti.
    """
    matches = list(pattern.finditer(text))
    if not matches:
        return []

    # Abbiamo le posizioni di tutti i match end. Se sono meno di min_parts-1,
    # usiamo tutti quelli disponibili (comunque meglio di niente).
    available = [m.end() for m in matches]

    if len(available) >= min_parts - 1:
        # Seleziona quelli meglio distribuiti
        step = len(available) / min_parts
        selected = [available[int(i * step)] for i in range(1, min_parts)]
    else:
        selected = available

    return selected


def split_block(block: dict, max_duration: float) -> list[dict]:
    """
    Se il blocco dura più di max_duration secondi, lo divide in sottoblocchi.
    Altrimenti restituisce il blocco originale in una lista.
    """
    duration = block["end_s"] - block["start_s"]
    if duration <= max_duration or not block["text"].strip():
        return [block]

    # Quanti sottoblocchi servono?
    num_parts = max(2, int(duration / max_duration) + 1)

    # Trova i punti di taglio
    cut_positions = find_split_points(block["text"], num_parts)

    if not cut_positions:
        return [block]

    # Dividi il testo
    parts = []
    prev = 0
    for cut_pos in cut_positions:
        part = block["text"][prev:cut_pos].strip()
        if part:
            parts.append(part)
        prev = cut_pos
    # Ultima parte
    last_part = block["text"][prev:].strip()
    if last_part:
        parts.append(last_part)

    if len(parts) <= 1:
        return [block]

    # Distribuisci i timestamp in modo uniforme
    part_duration = duration / len(parts)
    sub_blocks = []
    for i, part_text in enumerate(parts):
        sub_start = block["start_s"] + i * part_duration
        sub_end = sub_start + part_duration
        sub_blocks.append({
            "index": 0,  # verrà rinumerato dopo
            "start": seconds_to_srt(sub_start),
            "end": seconds_to_srt(sub_end),
            "start_s": sub_start,
            "end_s": sub_end,
            "text": part_text,
        })

    return sub_blocks


def process_srt(input_path: str, output_path: str, max_duration: float, renumber_only: bool = False) -> None:
    """Legge, processa e scrive il file SRT."""
    with open(input_path, "r", encoding="utf-8") as f:
        raw = f.read()

    # Normalizza line ending (Windows \r\n → \n)
    raw = raw.replace("\r\n", "\n")

    blocks = parse_srt(raw)
    if not blocks:
        print("❌ Nessun blocco SRT trovato nel file.")
        sys.exit(1)

    original_count = len(blocks)

    if renumber_only:
        # Salta lo splitting, rinumera e basta
        for i, block in enumerate(blocks, 1):
            block["index"] = i
        new_blocks = blocks
        split_count = 0
    else:
        # Processa ogni blocco (splitta se necessario)
        split_count = 0
        new_blocks = []
        for block in blocks:
            parts = split_block(block, max_duration)
            if len(parts) > 1:
                split_count += 1
            new_blocks.extend(parts)

        # Rinumerazione
        for i, block in enumerate(new_blocks, 1):
            block["index"] = i

    # Scrivi output
    output_lines = []
    for block in new_blocks:
        output_lines.append(str(block["index"]))
        output_lines.append(f"{block['start']} --> {block['end']}")
        output_lines.append(block["text"])
        output_lines.append("")  # riga vuota

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(output_lines) + "\n")

    print(f"📄 {original_count} blocchi → {len(new_blocks)} blocchi")
    if renumber_only:
        print(f"🔢 Rinumerazione completata")
    elif split_count > 0:
        print(f"✂️  {split_count} blocchi splittati (max {max_duration}s)")
    print(f"✅ Salvato: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Splitta i blocchi SRT troppo lunghi ai confini di frase.",
    )
    parser.add_argument("input", help="File SRT di input")
    parser.add_argument(
        "-o", "--output",
        default=None,
        help="File SRT di output (default: input-split.srt)",
    )
    parser.add_argument(
        "--max-duration",
        type=float,
        default=10.0,
        help="Durata massima in secondi per blocco (default: 10)",
    )
    parser.add_argument(
        "--renumber-only",
        action="store_true",
        help="Rinumera soltanto i blocchi SRT, senza splittare (utile dopo modifiche manuali)",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Sovrascrivi il file di input invece di crearne uno nuovo",
    )
    args = parser.parse_args()

    if not Path(args.input).is_file():
        print(f"❌ File non trovato: {args.input}")
        sys.exit(1)

    if args.in_place:
        output = args.input
    elif args.output:
        output = args.output
    else:
        output = str(Path(args.input).with_suffix("")) + "-split.srt"
    process_srt(args.input, output, args.max_duration, renumber_only=args.renumber_only)


if __name__ == "__main__":
    main()
