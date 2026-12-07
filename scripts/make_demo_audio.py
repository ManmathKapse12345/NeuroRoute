"""Make the Playground's spoken sample: frontend/public/demo/spoken-question.wav (added 2026-12-08).

It is "What does SSL stand for?", demo moment 2's typed question, spoken by the voice built into
Windows (System.Speech, no download, no API call), as 16 kHz mono 16-bit WAV: the rate Whisper
works at, and small enough for policy.yaml audio.max_bytes. To the pipeline it is an ordinary
recording; nothing anywhere special-cases it.

Run on Windows from the repo root: python scripts/make_demo_audio.py
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend" / "public" / "demo" / "spoken-question.wav"
TEXT = "What does SSL stand for?"

SCRIPT = """
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$voice.SetOutputToWaveFile($env:DEMO_AUDIO_OUT, $format)
$voice.Rate = -1
$voice.Speak($env:DEMO_AUDIO_TEXT)
$voice.Dispose()
"""


def main() -> None:
    if sys.platform != "win32":
        sys.exit("This uses the Windows voice; run it on Windows.")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    env = {"DEMO_AUDIO_OUT": str(OUT), "DEMO_AUDIO_TEXT": TEXT}
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
        check=True,
        env={**os.environ, **env},
    )
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes): {TEXT!r}")


if __name__ == "__main__":
    main()
