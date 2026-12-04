"""Music bed construction and a procedural fallback pad.

The music director selects licensed tracks from the library/providers. When no
track exists for a cue, `procedural_pad` synthesises an ambient drone (detuned
partials + slow filter movement). It is real audio but of BASIC quality and is
always reported as such in the production quality report.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

MOOD_CHORDS = {   # root frequency and intervals (semitones) per mood
    "epic": (55.0, [0, 7, 12, 15, 19]),
    "tension": (49.0, [0, 1, 7, 12, 13]),
    "melancholy": (58.27, [0, 3, 7, 10, 15]),
    "mystery": (46.25, [0, 6, 12, 15, 18]),
    "wonder": (65.41, [0, 4, 7, 11, 16]),
    "calm": (61.74, [0, 7, 12, 16, 19]),
}


def procedural_pad(out: Path, seconds: float, mood: str = "epic", sr: int = 48000, seed: int = 0) -> Path:
    root, ivs = MOOD_CHORDS.get(mood, MOOD_CHORDS["epic"])
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    sig = np.zeros((2, t.size))
    for k, iv in enumerate(ivs):
        f = root * 2 ** (iv / 12)
        for det, pan in ((-0.12, 0.3), (0.0, 0.5), (0.13, 0.7)):
            ph = rng.uniform(0, 2 * np.pi)
            amp = (0.5 / (k + 1)) * (0.6 + 0.4 * np.sin(2 * np.pi * (0.03 + 0.01 * k) * t + ph))
            w = amp * (np.sin(2 * np.pi * (f + det) * t + ph) + 0.25 * np.sin(2 * np.pi * 2 * (f + det) * t))
            sig[0] += w * (1 - pan)
            sig[1] += w * pan
    # two low-pass versions crossfaded slowly = moving filter colour
    from scipy.signal import lfilter
    dark = lfilter([0.012], [1, -0.988], sig, axis=1)
    bright = lfilter([0.05], [1, -0.95], sig, axis=1)
    mix = 0.5 + 0.5 * np.sin(2 * np.pi * 0.02 * t)
    sig = dark * (1 - mix) + bright * mix
    fade = np.minimum(1, np.minimum(t / 3, (seconds - t) / 3))
    sig *= fade
    sig /= (np.abs(sig).max() + 1e-9) / 0.5
    pcm = (sig.T * 32767).astype(np.int16)
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out


def bed_filter(cues: list[dict], total: float, first_input: int, out_label: str = "musicbed") -> tuple[list[str], list[str]]:
    """cues: [{"path": str, "start": s, "end": s, "volume": 0..1, "in_s": s, "loop": bool}]
    Returns (ffmpeg input args, filter strings). Each cue is faded in/out (2.5 s)
    and overlapping cues crossfade naturally through the mix."""
    args, filters, labels = [], [], []
    for k, c in enumerate(cues):
        dur = max(0.5, c["end"] - c["start"])
        loop = ["-stream_loop", "-1"] if c.get("loop", True) else []
        args += [*loop, "-ss", f"{c.get('in_s', 0):.3f}", "-t", f"{dur:.3f}", "-i", c["path"]]
        idx = first_input + k
        fi, fo = min(2.5, dur / 3), min(3.0, dur / 3)
        lab = f"[mc{k}]"
        filters.append(f"[{idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                       f"atrim=duration={dur:.3f},afade=t=in:d={fi:.2f},afade=t=out:st={dur - fo:.3f}:d={fo:.2f},"
                       f"volume={c.get('volume', 0.6):.3f},adelay={int(c['start'] * 1000)}:all=1{lab}")
        labels.append(lab)
    if not labels:
        return [], []
    if len(labels) == 1:
        filters.append(f"{labels[0]}apad,atrim=duration={total:.3f}[{out_label}]")
    else:
        filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,apad,atrim=duration={total:.3f}[{out_label}]")
    return args, filters
