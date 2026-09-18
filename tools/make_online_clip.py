#!/usr/bin/env python3
"""Build the Adjutant-online boot WAV.

StarCraft: Brood War's briefing line is copyrighted Blizzard audio, so this
synthesizes an original comms-style reading of the same words rather than
ripping the game file.
"""
from __future__ import annotations

import math
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "www" / "sound" / "adjutant-online.wav"
RATE = 22050
LINE = "Adjutant online. Good morning, Captain."


def _sapi_wav(dest: Path) -> None:
    ssml = f"""
<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">
  <voice name="Microsoft Zira Desktop">
    <prosody rate="-18%" pitch="-12%">
      Adjutant online.
      <break time="420ms"/>
      Good morning, Captain.
    </prosody>
  </voice>
</speak>
""".strip()
    ssml_path = dest.with_suffix(".ssml")
    ssml_path.write_text(ssml, encoding="utf-8")
    ps = rf"""
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {{
  $synth.SelectVoice('Microsoft Zira Desktop')
}} catch {{
  $synth.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female)
}}
$synth.Volume = 100
$synth.SetOutputToWaveFile('{str(dest).replace("'", "''")}')
$ssml = Get-Content -Raw -Encoding UTF8 '{str(ssml_path).replace("'", "''")}'
try {{
  $synth.SpeakSsml($ssml)
}} catch {{
  $synth.Speak('{LINE.replace("'", "''")}')
}}
$synth.Dispose()
"""
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        check=True,
        capture_output=True,
        text=True,
    )
    ssml_path.unlink(missing_ok=True)


def _read_mono(path: Path) -> tuple[int, list[float]]:
    with wave.open(str(path), "rb") as fh:
        ch = fh.getnchannels()
        sw = fh.getsampwidth()
        rate = fh.getframerate()
        n = fh.getnframes()
        raw = fh.readframes(n)
    if sw != 2:
        raise SystemExit(f"expected 16-bit pcm, got width={sw}")
    samples = list(struct.unpack("<" + "h" * (len(raw) // 2), raw))
    if ch == 2:
        samples = [(samples[i] + samples[i + 1]) / 2.0 for i in range(0, len(samples), 2)]
    else:
        samples = [float(s) for s in samples]
    if rate != RATE:
        samples = _resample(samples, rate, RATE)
        rate = RATE
    return rate, samples


def _resample(samples: list[float], src: int, dst: int) -> list[float]:
    if src == dst or not samples:
        return samples
    out_n = int(round(len(samples) * dst / src))
    out: list[float] = []
    for i in range(out_n):
        pos = i * (src / dst)
        i0 = int(pos)
        i1 = min(i0 + 1, len(samples) - 1)
        frac = pos - i0
        out.append(samples[i0] * (1.0 - frac) + samples[i1] * frac)
    return out


def _onepole_low(samples: list[float], cutoff: float, rate: int) -> list[float]:
    alpha = 1.0 - math.exp(-2.0 * math.pi * cutoff / rate)
    y = 0.0
    out = []
    for x in samples:
        y += alpha * (x - y)
        out.append(y)
    return out


def _highpass(samples: list[float], cutoff: float, rate: int) -> list[float]:
    low = _onepole_low(samples, cutoff, rate)
    return [a - b for a, b in zip(samples, low)]


def _tone(freq: float, ms: int, amp: float, rate: int) -> list[float]:
    n = int(rate * ms / 1000)
    fade = max(1, int(rate * 0.008))
    out = []
    for i in range(n):
        env = min(i, n - 1 - i, fade) / fade
        out.append(amp * env * math.sin(2.0 * math.pi * freq * i / rate))
    return out


def _radioize(samples: list[float], rate: int) -> list[float]:
    # Lead-in briefing chirp, then band-limited comms voice.
    lead = _tone(980, 70, 0.22, rate) + [0.0] * int(rate * 0.04) + _tone(1310, 110, 0.26, rate)
    lead += [0.0] * int(rate * 0.12)
    body = _highpass(samples, 280, rate)
    body = _onepole_low(body, 3400, rate)
    out: list[float] = []
    for i, x in enumerate(body):
        t = i / rate
        trem = 0.88 + 0.12 * math.sin(2.0 * math.pi * 42.0 * t)
        carrier = 1.0 + 0.11 * math.sin(2.0 * math.pi * 175.0 * t)
        y = x * trem * carrier
        # soft clip / comms grit
        y = math.tanh(y / 18000.0) * 22000.0
        out.append(y)
    # light slapback
    delay = int(rate * 0.018)
    mixed = list(out)
    for i in range(delay, len(out)):
        mixed[i] += 0.12 * out[i - delay]
    return lead + mixed


def _write(path: Path, samples: list[float], rate: int) -> None:
    peak = max((abs(s) for s in samples), default=1.0)
    gain = 0.89 * 32767.0 / peak if peak else 1.0
    packed = b"".join(
        struct.pack("<h", max(-32767, min(32767, int(s * gain)))) for s in samples
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(packed)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "sapi.wav"
        _sapi_wav(raw)
        rate, samples = _read_mono(raw)
    processed = _radioize(samples, rate)
    _write(OUT, processed, rate)
    print(f"wrote {OUT}  ({OUT.stat().st_size} bytes, {len(processed)/rate:.2f}s)")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(exc.stderr or str(exc))
        raise
