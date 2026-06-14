# Subtitler 🎬

Genera sottotitoli `.srt` da file video usando l'API speech-to-text di [OpenRouter](https://openrouter.ai) con il modello **Qwen3-ASR Flash**.

Perfetto per video di recite scolastiche, conferenze, lezioni — specialmente in italiano e in ambienti con audio non perfetto.

## ✨ Caratteristiche

- Estrae l'audio dal video con **ffmpeg** (WAV 16kHz mono)
- Divide l'audio in chunk configurabili (default 15s) per gestire video lunghi
- Trascrive tramite **OpenRouter STT API** (modello predefinito: `qwen/qwen3-asr-flash-2026-02-10`)
- Genera sottotitoli in formato **SRT** con timestamp precisi
- Retry automatico su errori di rete e rate limiting
- Supporto per qualsiasi lingua (codice ISO-639-1)
- Pulizia automatica dei file temporanei

## 📋 Requisiti

- **Python 3.10+**
- **ffmpeg** installato nel sistema
- **API key OpenRouter** ("gratuita" se paghi 10 dollari, [registrati qui](https://openrouter.ai))

## 🚀 Installazione

```bash
# Clona il repository
git clone https://github.com/Magneticdud/subtitler.git
cd subtitler

# Crea e attiva il virtual environment
python3 -m venv venv
source venv/bin/activate

# Installa le dipendenze
pip install -r requirements.txt
```

## 🔑 Configurazione

Imposta la tua API key OpenRouter come variabile d'ambiente:

```bash
export OPENROUTER_API_KEY='sk-or-v1-...'
```

Oppure crea un file `.env` (verrà caricato automaticamente):

```bash
cp .env.example .env
# Modifica .env con la tua chiave API reale
```

## 🎯 Uso base

```bash
python3 subtitler.py recita_scolastica.mp4
```

Genera `recita_scolastica.srt` nella stessa directory.

## ⚙️ Opzioni

```
python3 subtitler.py video.mp4 [opzioni]

Opzioni:
  -o, --output PATH        File SRT di output (default: stesso nome del video)
  --model MODEL_ID         Modello STT OpenRouter (default: qwen/qwen3-asr-flash-2026-02-10)
  --language CODE          Codice lingua ISO-639-1 (default: it)
  --chunk-duration SECONDI Durata chunk audio in secondi (default: 15)
  --overlap SECONDI        Secondi di overlap tra chunk per evitare parole troncate (default: 2)
  --resume N               Riprendi la trascrizione dal chunk N, usando il file .partial esistente
  --dry-run                Mostra chunk e costo stimato senza inviare richieste API
  --keep-audio             Conserva i file audio temporanei (per debug)
```

### Esempi

```bash
# Video in inglese, chunk da 30 secondi
python3 subtitler.py lecture.mp4 --language en --chunk-duration 30

# Output personalizzato e modello diverso
python3 subtitler.py film.mp4 -o film_subtitles.srt --model mistralai/voxtral-mini-transcribe

# Overlap più aggressivo per audio difficile (5s invece di 2s)
python3 subtitler.py recita.mp4 --overlap 5

# Riprendi dal chunk 7 dopo un'interruzione (usa il file .srt.partial)
python3 subtitler.py recita.mp4 --resume 7

# Prima di trascrivere, verifica quanti chunk e il costo stimato
python3 subtitler.py recita.mp4 --dry-run

# Conserva i file audio per ispezione
python3 subtitler.py recita.mp4 --keep-audio
```

## 🤖 Modelli disponibili

Per vedere tutti i modelli STT disponibili su OpenRouter:

```bash
curl "https://openrouter.ai/api/v1/models?output_modalities=transcription"
```

| Modello | ID | Note |
|---------|-----|------|
| Qwen3 ASR Flash | `qwen/qwen3-asr-flash-2026-02-10` | Eccellente in ambienti rumorosi, 52 lingue |
| Mistral Voxtral Mini | `mistralai/voxtral-mini-transcribe` | Open-weights, ottimo per privacy |
| NVIDIA Parakeet | `nvidia/parakeet-tdt-0.6b-v3` | Alta efficienza |
| Google Chirp 3 | `google/chirp-3` | Buona qualità generale |
| Microsoft MAI Transcribe | `microsoft/mai-transcribe-1.5` | Qualità enterprise |

## 🔧 Come funziona

1. **Estrazione audio** — ffmpeg converte il video in WAV 16kHz mono (formato ottimale STT)
2. **Divisione in chunk** — l'audio viene diviso in segmenti (default 15s) per:
   - Rispettare il timeout API di 60s
   - Ottenere timestamp SRT precisi (l'API non restituisce timestamp)

   ⚠️ **Perché 15 secondi e non 50?** L'API OpenRouter non restituisce
   timestamp a livello di parola — solo il testo. I timestamp SRT vengono
   quindi calcolati in base ai confini del chunk: ogni chunk diventa un
   sottotitolo che inizia all'inizio del chunk e finisce alla fine.
   Con chunk da 50s, se ci sono 40 secondi di silenzio all'inizio del chunk,
   il sottotitolo appare 40 secondi prima che qualcuno parli. Con 15s l'errore
   massimo è molto più contenuto. Puoi aumentare `--chunk-duration` per video
   con parlato continuo (es. conferenze) e diminuirlo per video con molte pause
   (es. recite).
3. **Trascrizione** — ogni chunk viene inviato all'API OpenRouter STT
4. **Generazione SRT** — il testo viene assemblato in blocchi SRT con timestamp

## ✂️ Post-processing: srt-splitter

Dopo la trascrizione, i blocchi SRT potrebbero essere troppo lunghi (es. 48 secondi di testo in un blocco solo). `srt-splitter.py` li divide automaticamente ai confini di frase.

### Uso base

```bash
# Splitta i blocchi più lunghi di 10 secondi
python3 srt-splitter.py sottotitoli.srt

# Sovrascrivi il file originale
python3 srt-splitter.py sottotitoli.srt --in-place

# Solo rinumerazione (dopo modifiche manuali)
python3 srt-splitter.py sottotitoli.srt --renumber-only --in-place
```

### Opzioni

```
python3 srt-splitter.py input.srt [opzioni]

Opzioni:
  -o, --output PATH        File SRT di output (default: input-split.srt)
  --max-duration SECONDI   Durata massima per blocco (default: 10)
  --renumber-only          Rinumerazione senza splitting
  --in-place               Sovrascrivi il file di input
```

### Algoritmo di splitting

1. **Fine frase**: taglia su `. ! ?` seguiti da spazio e maiuscola
2. **Clausole**: se non trova confini di frase, taglia su `, ;`
3. **Niente tagli a metà**: se non trova confini puliti, lascia il blocco intatto

## 🎞️ Embedding: srt-embed

Dopo aver generato e sistemato i sottotitoli, puoi embeddarli direttamente nel video MP4.

### Uso base

```bash
# Soft subtitles: attivabili/disattivabili dal player, nessuna ricodifica
python3 srt-embed.py recita.mp4 sottotitoli.srt

# Hard burn: sottotitoli impressi sul video (ricodifica a qualità alta)
python3 srt-embed.py recita.mp4 sottotitoli.srt --burn

# Output personalizzato
python3 srt-embed.py recita.mp4 sottotitoli.srt -o recita_con_sub.mp4
```

### Opzioni

```
python3 srt-embed.py video.mp4 sottotitoli.srt [opzioni]

Opzioni:
  -o, --output PATH   File video di output (default: video-subbed.mp4)
  --burn              Hard burn: imprime i sottotitoli sul video
```

## ⚠️ Compatibilità

Testato esclusivamente su **Linux**. Si dà per scontato che **ffmpeg** sia preinstallato e funzionante nel sistema — tutti gli script (`subtitler.py`, `srt-splitter.py`, `srt-embed.py`) lo richiamano via subprocess.

## 📄 Licenza

GNU General Public License v3.0 — vedi [LICENSE](LICENSE).

## 💡 Suggerimenti per risultati migliori

- **Audio di qualità**: più la fonte è pulita, migliore è la trascrizione
- **Lingua corretta**: specifica sempre `--language` per la lingua del video
- **Chunk più piccoli**: per audio con molte pause (recite teatrali), usa chunk da 10–15s per timestamp più precisi
- **Prova più modelli**: ogni modello ha punti di forza diversi, testane 2-3 sul tuo video
