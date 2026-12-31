"""Makes the sounds of the warnings: the built-in ones by calculation, the sentences of messages.json with a speech program.

usage: make.py [--piper FOLDER_OF_PIPER VOICE.onnx [MESSAGE ...]]        needs numpy and av

Without --piper only the built-in sounds are made; with messages, such as lidar_lost, only their sentences. The sentences were made with
  piper 2023.11.14-2 (MIT)       https://github.com/rhasspy/piper/releases/tag/2023.11.14-2
  the voice en_US-ljspeech-high  https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ljspeech/high
The model card of the voice names nothing but recordings with the licence "public domain". The program contains espeak-ng (GPL-3.0), which is used only
while the files are made: nothing of it is in the app or in this repository. See THIRD-PARTY-NOTICES.md.
Speech comes out a little different each time. After changing a sentence, listen to it.
"""
import json
import pathlib
import subprocess
import sys

import av
import numpy as np

RATE = 48000
SOUNDS = pathlib.Path(__file__).parents[1] / "modules/scanner-link/android/src/main/assets/sounds"


def tone(hz, seconds, harmonics=(1, 0, 0.5, 0, 0.3), fade=0.008):
    """hz: a number, or one for each sample"""
    n = round(RATE * seconds)
    phase = 2 * np.pi * np.cumsum(np.broadcast_to(np.asarray(hz, float), n)) / RATE
    out = sum(a * np.sin(phase * (i + 1)) for i, a in enumerate(harmonics))
    edge = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (RATE * fade))
    return out * edge


def rest(seconds):
    return np.zeros(round(RATE * seconds))


def row(*parts):
    return np.concatenate(parts)


def bell(hz, seconds):
    t = np.arange(round(RATE * seconds)) / RATE
    return sum(a * np.sin(2 * np.pi * hz * f * t) * np.exp(-t * d) for f, a, d in ((1, 1, 4), (2.76, 0.6, 7), (5.4, 0.25, 12))) * np.minimum(1, t / 0.002)


def built_in():
    """Different in rhythm and direction, not only in pitch, and all above 800 Hz or rich in overtones: a small speaker gives nothing below."""
    up_down = lambda s: 900 * 2.9 ** (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(round(RATE * s)) / RATE / s))  # noqa: E731
    saw = [1 / (i + 1) ** 0.5 for i in range(9)]
    return {
        "siren": row(tone(up_down(0.6), 0.6), tone(up_down(0.6), 0.6)),
        "two_tones": row(*[tone(hz, 0.2) for hz in (1600, 1050) * 3]),
        "horn": row(tone(430, 0.2, saw) + tone(545, 0.2, saw), rest(0.1), tone(430, 0.7, saw) + tone(545, 0.7, saw)),
        "falling": row(*[tone(hz, 0.22, (1, 0.4, 0.2)) for hz in (2500, 1900, 1400, 1000)]),
        "rising": row(*[tone(hz, 0.13, (1, 0.4, 0.2)) for hz in (1000, 1300, 1700, 2200, 2900)], tone(2900, 0.2, (1, 0.4, 0.2))),
        "beeps": row(*[row(tone(3000, 0.09, (1, 0.2)), rest(0.09)) for _ in range(4)]),
        "trill": row(*[row(*[tone(hz, 0.028, (1, 0.5, 0.3), 0.002) for hz in (1500, 1950) * 7], rest(0.16)) for _ in range(2)]),
        "ping": row(bell(1750, 0.35), bell(1750, 0.9)),
    }


def shaped(x, gain):
    """gain: of a frequency in Hz"""
    n = len(x) + RATE // 10
    return np.fft.irfft(np.fft.rfft(x, n) * gain(np.fft.rfftfreq(n, 1 / RATE)), n)[:len(x)]


def loud(x, rms):
    """Even and near the limit, because a phone in a bag is heard only if nothing is wasted."""
    for _ in range(4):
        x = x / np.abs(x).max()
        level = np.sqrt(np.convolve(x ** 2, np.ones(RATE // 50) / (RATE // 50), "same"))
        active = level > 0.03
        if np.sqrt(np.mean(x[active] ** 2)) >= rms:
            break
        x = x / np.maximum(level, 0.08) ** 0.35
        x = np.tanh(1.5 * x / np.abs(x).max())
    return x / np.abs(x).max() * 0.95


def spoken(program, voice, text):
    # "lie-dar": otherwise it sounds like "lighter"
    raw = subprocess.run([program / "piper", "--model", voice, "--output_raw", "--length_scale", "1.08", "--noise_scale", "0.5", "--sentence_silence", "0.25"],
                         input=text.replace("lidar", "lie-dar").encode(), capture_output=True, check=True).stdout
    x = np.frombuffer(raw, "<i2") / 32768
    n = len(x) * RATE // 22050
    spectrum = np.fft.rfft(x)
    x = np.fft.irfft(np.pad(spectrum, (0, n // 2 + 1 - len(spectrum))), n)
    sounding = np.flatnonzero(np.abs(x) > 0.02 * np.abs(x).max())
    x = x[max(0, sounding[0] - RATE // 50):sounding[-1] + RATE // 10]
    x = shaped(x, lambda f: 1 / (1 + (220 / np.maximum(f, 1)) ** 4) * (1 + 0.9 * np.exp(-(np.log2(np.maximum(f, 1) / 3000) / 0.8) ** 2)))
    return row(rest(0.12), loud(x, 0.28))


def write(name, x, bits):
    path = SOUNDS / f"{name}.ogg"
    path.parent.mkdir(exist_ok=True)
    with av.open(str(path), "w", format="ogg") as f:
        stream = f.add_stream("libopus", rate=RATE, layout="mono")
        stream.codec_context.bit_rate = bits
        stream.codec_context.options = {"application": "audio", "vbr": "on"}
        frame = av.AudioFrame.from_ndarray((np.clip(x, -1, 1) * 32767).astype("<i2")[None, :], "s16", "mono")
        frame.sample_rate = RATE
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            f.mux(packet)
    print(f"{path.name:28} {len(x) / RATE:4.1f} s {path.stat().st_size:6} bytes")


if __name__ == "__main__":
    speech = len(sys.argv) >= 4 and sys.argv[1] == "--piper"
    if len(sys.argv) > 1 and not speech:
        sys.exit(__doc__)
    only = sys.argv[4:]
    for name, x in built_in().items() if not only else ():
        write(name, x / np.abs(x).max() * 0.95, 48000)
    messages = json.loads((SOUNDS / "messages.json").read_text())["messages"] if speech else {}
    for code in only or messages:
        write(f"say/{code}", spoken(pathlib.Path(sys.argv[2]), sys.argv[3], messages[code]["say"]), 32000)
