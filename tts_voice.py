#!/usr/bin/env python3
"""Dead Reckoning Podcast — Upgraded Neural Voice Pipeline (Kokoro-82M ONNX + Studio Mastering).

Default voice: Kokoro-82M British female 'bf_isabella' blended 85/15 with 'bf_emma'
(warm, smooth, lower-register, human-like intimate British delivery) at speed 0.94,
mastered with warm low-mid studio EQ, gentle de-essing, soft broadcast compression,
and two-pass EBU R128 -16 LUFS normalization to 128 kbps / 44.1 kHz mono MP3.

Usage:
  /workspace/podcast/dead-reckoning/tts-env/bin/python /workspace/podcast/dead-reckoning/tts_voice.py \
      INPUT_SCRIPT.txt OUTPUT.mp3 [--voice bf_isabella] [--blend bf_emma:0.15] [--speed 0.94]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "tts-models" / "kokoro-v1.0.onnx"
VOICES_PATH = BASE_DIR / "tts-models" / "voices-v1.0.bin"


def clean_text_for_tts(text: str) -> list[str]:
    """Split script into natural spoken paragraphs/chunks (<=400 chars each) preserving cadence."""
    text = text.replace("\r\n", "\n").replace("\u2014", ", ").replace("\u2013", " to ")
    raw_paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    for para in raw_paras:
        para = re.sub(r"\s+", " ", para).strip()
        para = re.sub(r"^#+\s*", "", para)
        if len(para) <= 400:
            chunks.append(para)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para)
        buf = ""
        for sent in sentences:
            if not sent:
                continue
            if buf and len(buf) + 1 + len(sent) > 400:
                chunks.append(buf.strip())
                buf = sent
            else:
                buf = f"{buf} {sent}".strip() if buf else sent
        if buf:
            chunks.append(buf.strip())
    return chunks


def build_voice_style(kokoro: Kokoro, primary: str, blend: str | None):
    style = kokoro.get_voice_style(primary)
    if blend:
        other_name, weight_str = blend.split(":")
        w = float(weight_str)
        other = kokoro.get_voice_style(other_name)
        style = (1.0 - w) * style + w * other
    return style


def synthesize_wav(
    script_text: str,
    wav_path: Path,
    voice: str = "bf_isabella",
    speed: float = 0.94,
    blend: str | None = None,
    para_pause_sec: float = 0.50,
) -> tuple[float, int]:
    kokoro = Kokoro(str(MODEL_PATH), str(VOICES_PATH))
    style = build_voice_style(kokoro, voice, blend)
    chunks = clean_text_for_tts(script_text)
    if not chunks:
        raise ValueError("Script has no spoken text.")

    sr = 24000
    pause_samples = np.zeros(int(sr * para_pause_sec), dtype=np.float32)
    lead_silence = np.zeros(int(sr * 0.4), dtype=np.float32)
    tail_silence = np.zeros(int(sr * 1.2), dtype=np.float32)

    pieces: list[np.ndarray] = [lead_silence]
    t0 = time.time()
    for idx, chunk in enumerate(chunks, 1):
        samples, chunk_sr = kokoro.create(chunk, voice=style, speed=speed, lang="en-gb")
        sr = chunk_sr
        peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
        if peak > 0.84:
            samples = samples * (0.84 / peak)
        pieces.append(samples.astype(np.float32))
        pieces.append(pause_samples)
        if idx % 20 == 0 or idx == len(chunks):
            elapsed = time.time() - t0
            print(f"  [TTS] chunk {idx}/{len(chunks)} ({elapsed:.1f}s elapsed)", flush=True)

    pieces.append(tail_silence)
    audio = np.concatenate(pieces)
    sf.write(str(wav_path), audio, sr, subtype="PCM_24")
    return len(audio) / sr, sr


def master_to_mp3(wav_path: Path, mp3_path: Path, target_lufs: float = -16.0) -> dict:
    """Apply warm studio broadcast mastering + two-pass EBU R128 loudnorm -> 128k 44.1kHz mono MP3."""
    tone_chain = (
        "highpass=f=65,"
        "equalizer=f=195:t=h:w=110:g=2.8,"
        "equalizer=f=380:t=h:w=140:g=-1.8,"
        "equalizer=f=3200:t=h:w=1200:g=1.5,"
        "equalizer=f=7000:t=h:w=1800:g=-2.5,"
        "acompressor=threshold=-20dB:ratio=2.5:attack=12:release=140:makeup=2,"
        "alimiter=limit=0.84:attack=5:release=50"
    )

    p1 = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-i", str(wav_path),
            "-af", f"{tone_chain},loudnorm=I={target_lufs}:TP=-1.5:LRA=7:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, check=True,
    )
    m = re.search(r"\{\s*\"input_i\".*?\}", p1.stderr, re.S)
    if not m:
        raise RuntimeError(f"Could not parse loudnorm Pass 1 JSON:\n{p1.stderr[-800:]}")
    stats = json.loads(m.group(0))

    ln_filter = (
        f"{tone_chain},"
        f"loudnorm=I={target_lufs}:TP=-1.5:LRA=7:linear=true:"
        f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
        f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
        f"offset={stats['target_offset']}"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-i", str(wav_path),
            "-af", ln_filter,
            "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k",
            str(mp3_path),
        ],
        capture_output=True, text=True, check=True,
    )

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size,bit_rate", "-of", "json", str(mp3_path)],
        capture_output=True, text=True, check=True,
    )
    fmt = json.loads(probe.stdout)["format"]

    verify = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(mp3_path),
            "-af", "ebur128=peak=true", "-f", "null", "-",
        ],
        capture_output=True, text=True, check=True,
    )
    lufs_all = re.findall(r"I:\s*([-\d.]+)\s*LUFS", verify.stderr)
    tp_all = re.findall(r"Peak:\s*([-\d.]+)\s*dBFS", verify.stderr)
    lufs_m = lufs_all[-1] if lufs_all else None
    tp_m = tp_all[-1] if tp_all else None
    return {
        "duration_sec": round(float(fmt["duration"]), 2),
        "size_bytes": int(fmt["size"]),
        "bit_rate": int(fmt["bit_rate"]),
        "integrated_lufs": float(lufs_m) if lufs_m else None,
        "true_peak_dbfs": float(tp_m) if tp_m else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Synthesize & master a Dead Reckoning episode MP3.")
    ap.add_argument("input_txt", type=Path, help="Plain-text narration script")
    ap.add_argument("output_mp3", type=Path, help="Output mastered MP3 path")
    ap.add_argument("--voice", default="bf_isabella", help="Primary Kokoro voice (default: bf_isabella)")
    ap.add_argument("--blend", default="bf_emma:0.15", help="Optional blend voice:weight or 'none'")
    ap.add_argument("--speed", type=float, default=0.94, help="Speaking speed (default: 0.94)")
    ap.add_argument("--lufs", type=float, default=-16.0, help="Target integrated LUFS (default: -16.0)")
    args = ap.parse_args()

    blend = None if args.blend.lower() in ("none", "", "off") else args.blend
    script_text = args.input_txt.read_text(encoding="utf-8")
    args.output_mp3.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "raw.wav"
        print(f"Synthesizing with Kokoro-82M (voice={args.voice}, blend={blend}, speed={args.speed})...", flush=True)
        raw_dur, sr = synthesize_wav(script_text, wav_path, voice=args.voice, speed=args.speed, blend=blend)
        print(f"Raw audio synthesized: {raw_dur:.1f}s @ {sr} Hz. Mastering to {args.output_mp3}...", flush=True)
        meta = master_to_mp3(wav_path, args.output_mp3, target_lufs=args.lufs)
        print("MASTERING_COMPLETE:", json.dumps(meta))


if __name__ == "__main__":
    main()
