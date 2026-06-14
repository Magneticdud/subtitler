#!/usr/bin/env python3
#
# subtitler.py — Estrazione audio da video e generazione di sottotitoli SRT
# via OpenRouter Speech-to-Text API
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
subtitler.py — Estrae l'audio da un video, lo trascrive via OpenRouter STT API
(Qwen3-ASR o altro modello) e genera un file SRT di sottotitoli.

Uso:
    python3 subtitler.py video.mp4 [--output sottotitoli.srt]

Requisiti:
    - ffmpeg installato
    - OpenRouter API key in variabile d'ambiente OPENROUTER_API_KEY
    - Python 3.10+
    - pip install requests
"""

import argparse
import base64
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv non installato, si usa solo os.environ

# ─── configurazione ──────────────────────────────────────────────────────────

OPENROUTER_STT_URL = "https://openrouter.ai/api/v1/audio/transcriptions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
DEFAULT_MODEL = "qwen/qwen3-asr-flash-2026-02-10"
DEFAULT_LANGUAGE = "it"  # italiano
DEFAULT_CHUNK_SECONDS = 15  # secondi per chunk audio (max upstream: 60s)
DEFAULT_OVERLAP_SECONDS = 2  # secondi di overlap tra chunk consecutivi
MAX_RETRIES = 3
RETRY_DELAY = 3  # secondi tra un retry e l'altro
HTTP_TIMEOUT = 65  # timeout HTTP (upstream provider: 60s)
INTER_CHUNK_DELAY = 1.5  # pausa tra chunk per evitare rate limit
HTTP_REFERER = "https://github.com/Magneticdud/subtitler.git"
X_TITLE = "Subtitler"

# ─── funzioni audio ──────────────────────────────────────────────────────────


def get_audio_duration(audio_path: str) -> float:
    """Restituisce la durata in secondi del file audio."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def extract_audio(video_path: str, output_dir: str) -> str:
    """
    Estrae l'audio dal video come WAV 16kHz mono.
    Restituisce il percorso del file audio estratto.
    """
    audio_path = os.path.join(output_dir, "audio.wav")

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-vn",                     # no video
        "-acodec", "pcm_s16le",    # WAV PCM 16-bit
        "-ar", "16000",            # 16 kHz
        "-ac", "1",                # mono
        audio_path,
    ]

    print(f"🎬 Estrazione audio da: {video_path}")
    subprocess.run(cmd, capture_output=True, check=True)
    print(f"✅ Audio estratto: {audio_path}")

    size_mb = os.path.getsize(audio_path) / (1024 * 1024)
    duration = get_audio_duration(audio_path)
    print(f"   Durata: {duration:.1f}s  |  Dimensione: {size_mb:.1f} MB")
    return audio_path


def split_audio(audio_path: str, output_dir: str, chunk_seconds: int, overlap_seconds: int = 0) -> list[tuple[str, float, float]]:
    """
    Divide l'audio in chunk di chunk_seconds secondi, con overlap_seconds
    di sovrapposizione tra chunk consecutivi.
    Restituisce una lista di (path_chunk, inizio_sec, fine_sec).
    """
    duration = get_audio_duration(audio_path)
    step = chunk_seconds - overlap_seconds
    if step <= 0:
        raise ValueError(f"overlap ({overlap_seconds}s) deve essere minore di chunk_duration ({chunk_seconds}s)")

    chunks = []
    start = 0.0

    while start < duration:
        end = min(start + chunk_seconds, duration)
        if end - start < 0.5:  # salta chunk troppo piccoli
            break

        chunk_name = f"chunk_{int(start):06d}_{int(end):06d}.wav"
        chunk_path = os.path.join(output_dir, chunk_name)

        cmd = [
            "ffmpeg", "-y",
            "-i", audio_path,
            "-ss", str(start),
            "-t", str(end - start),
            "-acodec", "pcm_s16le",
            "-ar", "16000",
            "-ac", "1",
            chunk_path,
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        chunks.append((chunk_path, start, end))
        start += step

    if overlap_seconds > 0:
        print(f"✂️  Audio diviso in {len(chunks)} chunk da ~{chunk_seconds}s (overlap: {overlap_seconds}s)")
    else:
        print(f"✂️  Audio diviso in {len(chunks)} chunk da ~{chunk_seconds}s")
    return chunks


# ─── API OpenRouter ──────────────────────────────────────────────────────────


def transcribe_chunk(
    chunk_path: str,
    api_key: str,
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
) -> str | None:
    """
    Invia un chunk audio all'API STT di OpenRouter e restituisce il testo.
    In caso di errore, ritenta fino a MAX_RETRIES volte.
    """
    # Leggi e codifica in base64
    with open(chunk_path, "rb") as f:
        audio_data = base64.b64encode(f.read()).decode("utf-8")

    # Determina formato
    suffix = Path(chunk_path).suffix.lower().lstrip(".")
    format_map = {"wav": "wav", "mp3": "mp3", "flac": "flac", "m4a": "m4a", "ogg": "ogg"}
    audio_format = format_map.get(suffix, "wav")

    payload = {
        "model": model,
        "input_audio": {
            "data": audio_data,
            "format": audio_format,
        },
        "language": language,
        "temperature": 0.0,  # più deterministico
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": HTTP_REFERER,
        "X-Title": X_TITLE,
    }

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.post(OPENROUTER_STT_URL, json=payload, headers=headers, timeout=HTTP_TIMEOUT)

            if resp.status_code == 200:
                data = resp.json()
                text = data.get("text", "").strip()
                # Stampa usage per info
                usage = data.get("usage", {})
                if usage:
                    cost = usage.get("cost", 0)
                    dur = usage.get("seconds", 0)
                    print(f"   📝 chunk trascritto ({len(text)} caratteri) — costo: ${cost:.4f}, durata audio: {dur:.1f}s")
                return text

            elif resp.status_code == 429:
                wait = RETRY_DELAY * (2 ** (attempt - 1))
                print(f"   ⚠️  Rate limit, attendo {wait}s (tentativo {attempt}/{MAX_RETRIES})")
                time.sleep(wait)

            elif resp.status_code in (500, 502, 503):
                wait = RETRY_DELAY * (2 ** (attempt - 1))
                print(f"   ⚠️  Errore server {resp.status_code}, attendo {wait}s (tentativo {attempt}/{MAX_RETRIES})")
                time.sleep(wait)

            elif resp.status_code == 401:
                print(f"   ❌ API key non valida (401). Verifica OPENROUTER_API_KEY.")
                raise SystemExit(1)

            else:
                try:
                    error_data = resp.json()
                except Exception:
                    error_data = resp.text[:500]
                msg = f"HTTP {resp.status_code}: {error_data}"
                last_error = msg
                print(f"   ❌ {msg}")
                break

        except requests.exceptions.Timeout:
            wait = RETRY_DELAY * (2 ** (attempt - 1))
            print(f"   ⚠️  Timeout, attendo {wait}s (tentativo {attempt}/{MAX_RETRIES})")
            time.sleep(wait)
        except requests.exceptions.RequestException as e:
            wait = RETRY_DELAY * (2 ** (attempt - 1))
            print(f"   ⚠️  Errore rete: {e}, attendo {wait}s (tentativo {attempt}/{MAX_RETRIES})")
            time.sleep(wait)

    if last_error:
        print(f"   ❌ Fallito dopo {MAX_RETRIES} tentativi: {last_error}")
    return None


def transcribe_all_chunks(
    chunks: list[tuple[str, float, float]],
    api_key: str,
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    partial_output: str | None = None,
    resume_from: int = 1,
    existing_blocks: list[tuple[str, float, float]] | None = None,
) -> list[tuple[str, float, float]]:
    """
    Trascrive tutti i chunk audio e restituisce una lista di
    (testo, inizio_sec, fine_sec).

    Se partial_output è specificato, dopo ogni chunk trascritto
    con successo salva un SRT parziale. Così se un chunk successivo
    fallisce o il processo viene interrotto, i chunk già fatti
    non vanno persi.

    Se resume_from > 1, salta i primi (resume_from - 1) chunk.
    Se existing_blocks è fornito, li antepone al partial SRT
    (usato per la modalità --resume).
    """
    results: list[tuple[str, float, float]] = []
    total = len(chunks)
    skipped = 0

    for i, (chunk_path, start, end) in enumerate(chunks, 1):
        chunk_name = Path(chunk_path).name

        if i < resume_from:
            skipped += 1
            print(f"\n⏭️  [{i}/{total}] Saltato chunk {chunk_name} (già trascritto)")
            continue

        print(f"\n🎤 [{i}/{total}] Trascrizione chunk {chunk_name} ({start:.0f}s–{end:.0f}s)")

        text = transcribe_chunk(chunk_path, api_key, model=model, language=language)

        if text:
            results.append((text, start, end))
        else:
            # Chunk senza testo rilevato — lo segnaliamo ma non blocchiamo
            print(f"   🔇 nessun testo rilevato in questo chunk")

        # Salva progresso parziale dopo ogni chunk
        if partial_output and results:
            partial = merge_overlapping_transcriptions(results)
            if existing_blocks:
                partial = list(existing_blocks) + partial
            generate_srt(partial, partial_output, silent=True)

        # Pausa tra chunk per rispettare i rate limit
        if i < total:
            time.sleep(INTER_CHUNK_DELAY)

    if skipped > 0:
        print(f"\n⏭️  {skipped} chunk saltati, {len(results)} nuovi chunk trascritti")

    return results


# ─── merge overlap ──────────────────────────────────────────────────────────


def _find_word_overlap(text_a: str, text_b: str) -> int:
    """
    Trova quante parole in fondo a text_a si ripetono all'inizio di text_b.
    Restituisce il numero di parole sovrapposte.
    """
    words_a = text_a.split()
    words_b = text_b.split()

    if not words_a or not words_b:
        return 0

    # Cerca il massimo overlap: suffix di A == prefix di B
    max_overlap = min(len(words_a), len(words_b), 20)  # limite ragionevole
    for n in range(max_overlap, 0, -1):
        if words_a[-n:] == words_b[:n]:
            return n

    return 0


def merge_overlapping_transcriptions(
    transcriptions: list[tuple[str, float, float]],
) -> list[tuple[str, float, float]]:
    """
    Unisce trascrizioni di chunk sovrapposti in blocchi puliti:
    - Deduplica il testo ai bordi trovando parole in comune
    - Assegna timestamp che partizionano l'overlap a metà
    """
    if not transcriptions:
        return []

    merged: list[tuple[str, float, float]] = []

    for i, (text, chunk_start, chunk_end) in enumerate(transcriptions):
        clean_text = text

        # Deduplica con il chunk precedente
        if i > 0:
            prev_text = transcriptions[i - 1][0]
            overlap_words = _find_word_overlap(prev_text, text)
            if overlap_words > 0:
                words = text.split()
                clean_text = " ".join(words[overlap_words:])

        # Calcola timestamp puliti: l'overlap viene spartito a metà
        if i == 0:
            srt_start = chunk_start
        else:
            prev_end = transcriptions[i - 1][2]
            srt_start = (chunk_start + prev_end) / 2  # metà dell'overlap

        if i == len(transcriptions) - 1:
            srt_end = chunk_end
        else:
            next_start = transcriptions[i + 1][1]
            srt_end = (chunk_end + next_start) / 2  # metà dell'overlap

        if clean_text:
            merged.append((clean_text, srt_start, srt_end))

    return merged


# ─── generazione SRT ─────────────────────────────────────────────────────────


def format_srt_timestamp(total_seconds: float) -> str:
    """Converte secondi nel formato SRT HH:MM:SS,mmm."""
    hours = int(total_seconds // 3600)
    minutes = int((total_seconds % 3600) // 60)
    seconds = int(total_seconds % 60)
    millis = int((total_seconds - int(total_seconds)) * 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def generate_srt(
    transcriptions: list[tuple[str, float, float]],
    output_path: str,
    silent: bool = False,
) -> None:
    """
    Genera un file SRT dai risultati della trascrizione.
    Ogni chunk diventa un blocco di sottotitoli.
    Se silent=True non stampa nulla (usato per i salvataggi parziali).
    """
    blocks = []
    for i, (text, start, end) in enumerate(transcriptions, 1):
        start_ts = format_srt_timestamp(start)
        end_ts = format_srt_timestamp(end)
        blocks.append(f"{i}\n{start_ts} --> {end_ts}\n{text}\n")

    content = "\n".join(blocks) + "\n"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)

    if not silent:
        print(f"\n📄 SRT generato: {output_path}")
        print(f"   {len(blocks)} blocchi di sottotitoli")


# ─── main ────────────────────────────────────────────────────────────────────


def _parse_partial_srt(path: str) -> list[tuple[str, float, float]]:
    """
    Legge un file SRT (es. il .partial) e restituisce blocchi
    nel formato (testo, start_sec, end_sec) — lo stesso di
    merge_overlapping_transcriptions.
    """
    import re
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()

    raw = raw.replace("\r\n", "\n")
    pattern = re.compile(
        r"\d+\n"
        r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})\n"
        r"((?:.+\n?)+?)(?=\n\d+\n|\n*$)",
        re.MULTILINE,
    )

    blocks: list[tuple[str, float, float]] = []
    for m in pattern.finditer(raw):
        start_s = _srt_to_seconds(m.group(1))
        end_s = _srt_to_seconds(m.group(2))
        text = m.group(3).strip()
        if text:
            blocks.append((text, start_s, end_s))
    return blocks


def _srt_to_seconds(ts: str) -> float:
    """Converte HH:MM:SS,mmm in secondi float."""
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


# ─── dry-run ───────────────────────────────────────────────────────────────


def _get_model_pricing(model: str, api_key: str) -> dict | None:
    """
    Interroga l'API OpenRouter per ottenere i prezzi del modello.
    Restituisce un dict con 'per_second' e 'per_token' o None se fallisce.
    """
    try:
        url = f"{OPENROUTER_MODELS_URL}/{model}"
        headers = {"Authorization": f"Bearer {api_key}"}
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
        pricing = data.get("pricing", {})
        # I modelli STT possono avere pricing per secondo o per token
        result: dict = {}
        if "input" in pricing:
            # Pricing per token (nuovi modelli)
            result["per_token_input"] = float(pricing["input"])
            result["per_token_output"] = float(pricing.get("output", pricing["input"]))
        # Alcuni modelli hanno pricing flat per secondo nell'endpoint STT
        # Cerchiamo nei metadata
        per_second = pricing.get("per_second")
        if per_second:
            result["per_second"] = float(per_second)
        return result if result else None
    except Exception:
        return None


def _dry_run_info(
    chunks: list[tuple[str, float, float]],
    model: str,
    api_key: str,
) -> None:
    """Stampa informazioni sul dry-run: chunk e costo stimato."""
    total_audio_seconds = sum(end - start for _, start, end in chunks)
    print(f"\n📊 DRY RUN — nessuna richiesta di trascrizione verrà inviata")
    print(f"   Modello: {model}")
    print(f"   Chunk totali: {len(chunks)}")
    print(f"   Audio totale: {total_audio_seconds:.0f}s ({total_audio_seconds / 60:.1f} min)")
    print()

    # Dettaglio chunk
    print("   Dettaglio chunk:")
    for i, (path, start, end) in enumerate(chunks, 1):
        dur = end - start
        print(f"     {i:3d}.  {start:7.1f}s → {end:7.1f}s  ({dur:.0f}s)")

    # Stima costo
    pricing = _get_model_pricing(model, api_key)
    if pricing:
        if "per_second" in pricing:
            est = total_audio_seconds * pricing["per_second"]
            print(f"\n   💰 Costo stimato: ~${est:.4f} ({pricing['per_second']:.6f} $/s × {total_audio_seconds:.0f}s)")
        elif "per_token_input" in pricing:
            # Stima molto approssimativa: ~20 token al secondo per l'audio
            est_tokens = total_audio_seconds * 20
            est_input = est_tokens * pricing["per_token_input"]
            est_output = est_tokens * 0.25 * pricing["per_token_output"]
            est = est_input + est_output
            print(f"\n   💰 Costo stimato: ~${est:.4f}")
            print(f"      (stima ~{est_tokens:.0f} token input, pricing ${pricing['per_token_input']:.8f}/token)")
    else:
        print(f"\n   💰 Costo: impossibile stimare (modello non trovato o pricing non disponibile)")
        print(f"      Controlla https://openrouter.ai/models per i prezzi aggiornati.")

    print()


def main():
    parser = argparse.ArgumentParser(
        description="Estrae audio da un video, trascrive via OpenRouter STT e genera un file SRT.",
    )
    parser.add_argument("video", help="Percorso del file video di input")
    parser.add_argument(
        "-o", "--output",
        default=None,
        help="Percorso del file SRT di output (default: stesso nome del video con .srt)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Modello STT OpenRouter (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--language",
        default=DEFAULT_LANGUAGE,
        help=f"Codice lingua ISO-639-1 (default: {DEFAULT_LANGUAGE})",
    )
    parser.add_argument(
        "--chunk-duration",
        type=int,
        default=DEFAULT_CHUNK_SECONDS,
        help=f"Durata in secondi di ogni chunk audio (default: {DEFAULT_CHUNK_SECONDS})",
    )
    parser.add_argument(
        "--overlap",
        type=int,
        default=DEFAULT_OVERLAP_SECONDS,
        help=f"Secondi di overlap tra chunk consecutivi per evitare parole troncate (default: {DEFAULT_OVERLAP_SECONDS}, 0 per disabilitare)",
    )
    parser.add_argument(
        "--resume",
        type=int,
        default=1,
        metavar="N",
        help="Riprendi la trascrizione dal chunk N (1-based). Usa il file .partial esistente.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Mostra quanti chunk verranno creati e il costo stimato, senza trascrivere",
    )
    parser.add_argument(
        "--keep-audio",
        action="store_true",
        help="Non cancellare i file audio temporanei",
    )

    args = parser.parse_args()

    # Validazione input
    if not os.path.isfile(args.video):
        print(f"❌ File video non trovato: {args.video}")
        sys.exit(1)

    # Validazione overlap
    if args.overlap >= args.chunk_duration:
        print(f"❌ overlap ({args.overlap}s) deve essere minore di chunk-duration ({args.chunk_duration}s)")
        sys.exit(1)

    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("❌ Variabile d'ambiente OPENROUTER_API_KEY non impostata.")
        print("   Esportala con: export OPENROUTER_API_KEY='sk-or-...'")
        sys.exit(1)

    # Output SRT
    if args.output:
        output_path = args.output
    else:
        output_path = str(Path(args.video).with_suffix(".srt"))

    # File parziale: salvato dopo ogni chunk, cancellato a fine esecuzione
    partial_output = output_path + ".partial"

    # Signal handler: su Ctrl+C avvisa che il parziale è già salvato
    def _on_interrupt(_sig, _frame):
        print(f"\n⚠️  Interrotto! SRT parziale salvato in: {partial_output}")
        sys.exit(1)
    signal.signal(signal.SIGINT, _on_interrupt)

    # Carica blocchi esistenti se --resume
    existing_blocks: list[tuple[str, float, float]] = []
    if args.resume > 1:
        if not os.path.exists(partial_output):
            print(f"❌ File parziale {partial_output} non trovato. Impossibile riprendere.")
            print("   Esegui prima senza --resume per creare il partial.")
            sys.exit(1)
        existing_blocks = _parse_partial_srt(partial_output)
        print(f"📂 Ripresa da chunk {args.resume}: {len(existing_blocks)} blocchi già presenti in .partial")

    # Directory temporanea per i file audio
    tmpdir = tempfile.mkdtemp(prefix="subtitler_")
    print(f"📁 Directory temporanea: {tmpdir}")

    try:
        # 1. Estrai audio
        audio_path = extract_audio(args.video, tmpdir)

        # 2. Dividi in chunk (con overlap per evitare parole troncate)
        chunks = split_audio(audio_path, tmpdir, args.chunk_duration, args.overlap)
        if not chunks:
            print("❌ Nessun chunk generato")
            sys.exit(1)

        # Dry-run: mostra info e esci senza trascrivere
        if args.dry_run:
            _dry_run_info(chunks, args.model, api_key)
            sys.exit(0)

        # Validazione resume
        if args.resume > len(chunks):
            print(f"❌ --resume {args.resume} supera il numero di chunk ({len(chunks)})")
            sys.exit(1)

        # 3. Trascrivi i chunk (salva progresso parziale dopo ognuno)
        print(f"\n🤖 Trascrizione con modello: {args.model}")
        print(f"   Lingua: {args.language}")
        raw_transcriptions = transcribe_all_chunks(
            chunks, api_key, model=args.model, language=args.language,
            partial_output=partial_output,
            resume_from=args.resume,
            existing_blocks=existing_blocks,
        )

        # 4. Unisci i chunk sovrapposti (deduplica testo, sistema timestamp)
        new_merged = merge_overlapping_transcriptions(raw_transcriptions)

        # Se stiamo riprendendo, assicura timestamp monotòni tra
        # l'ultimo blocco esistente e il primo nuovo blocco.
        if existing_blocks and new_merged:
            last_end = existing_blocks[-1][2]
            first_new = new_merged[0]
            if first_new[1] < last_end:
                new_merged[0] = (first_new[0], last_end + 0.001, first_new[2])

        transcriptions = existing_blocks + new_merged
        total_raw = len(existing_blocks) + len(raw_transcriptions)
        print(f"🔗 Chunk uniti: {total_raw} raw → {len(transcriptions)} blocchi SRT")

        if not transcriptions:
            print("\n❌ Nessun blocco dopo il merge.")
            sys.exit(1)

        # 5. Genera SRT finale
        generate_srt(transcriptions, output_path)

    except subprocess.CalledProcessError as e:
        print(f"\n❌ Errore con ffmpeg/ffprobe: {e}")
        if e.stderr:
            print(f"   {e.stderr.decode()[:500]}")
        if os.path.exists(partial_output):
            print(f"💾 SRT parziale disponibile: {partial_output}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Errore imprevisto: {e}")
        if os.path.exists(partial_output):
            print(f"💾 SRT parziale disponibile: {partial_output}")
        sys.exit(1)
    else:
        # Successo: rimuovi il file parziale
        if os.path.exists(partial_output):
            os.unlink(partial_output)
    finally:
        if not args.keep_audio:
            shutil.rmtree(tmpdir, ignore_errors=True)
            print(f"🧹 Directory temporanea rimossa")
        else:
            print(f"📁 File audio conservati in: {tmpdir}")

    print(f"\n🎉 Fatto! Sottotitoli salvati in: {output_path}")


if __name__ == "__main__":
    main()
