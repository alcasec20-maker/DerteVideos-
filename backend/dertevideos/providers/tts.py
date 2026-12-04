"""Narration providers with word timings.

* ElevenLabs `/v1/text-to-speech/{voice}/with-timestamps` returns character
  alignment, converted here to word timings.
* OpenAI `/v1/audio/speech` returns audio only; word timings then come from the
  ASR aligner (OpenAI transcription with word granularity) or, if no ASR is
  available, from the offline speech-segment aligner (approximate, labelled).
Status: implemented against the public APIs; not verified live from the build
environment (no outbound network). No provider ever returns synthetic audio.
"""
from __future__ import annotations

import base64
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

import requests


class TTSError(Exception):
    pass


@dataclass
class TTSResult:
    path: Path
    words: list[dict] | None = None        # [{"w": str, "start": s, "end": s}]
    timing_source: str = "none"            # provider | asr | estimated | none
    chars: int = 0
    meta: dict = field(default_factory=dict)


class TTSProvider(ABC):
    name: str
    price_key: str

    @abstractmethod
    def synthesize(self, text: str, out: Path, *, voice: str | None = None, language: str = "es-ES",
                   style: dict | None = None) -> TTSResult: ...


def chars_to_words(chars: list[str], starts: list[float], ends: list[float]) -> list[dict]:
    words, cur, s0, e0 = [], "", None, None
    for ch, s, e in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append({"w": cur, "start": round(s0, 3), "end": round(e0, 3)})
            cur, s0 = "", None
            continue
        if s0 is None:
            s0 = s
        cur += ch
        e0 = e
    if cur:
        words.append({"w": cur, "start": round(s0, 3), "end": round(e0, 3)})
    return words


class ElevenLabsTTS(TTSProvider):
    name, price_key = "elevenlabs", "elevenlabs_per_1k_chars"
    BASE = "https://api.elevenlabs.io/v1"
    DEFAULT_MODEL = "eleven_multilingual_v2"

    def __init__(self, api_key: str, default_voice: str = ""):
        self.key, self.default_voice = api_key, default_voice

    def pick_spanish_voice(self) -> str | None:
        """Prefer Castilian/Spain-accented voices, then any Spanish voice."""
        vs = self.voices("es")
        def rank(v):
            txt = f"{v.get('accent')} {v.get('language')} {v.get('name')}".lower()
            return (0 if any(k in txt for k in ("castil", "spain", "españa", "peninsular", "madrid")) else
                    1 if "spanish" in txt or " es" in f" {txt}" else 2, v.get("gender") != "male")
        vs = sorted(vs, key=rank)
        return vs[0]["id"] if vs and rank(vs[0])[0] < 2 else (vs[0]["id"] if vs else None)

    def voices(self, language: str = "es") -> list[dict]:
        r = requests.get(f"{self.BASE}/voices", headers={"xi-api-key": self.key}, timeout=30)
        r.raise_for_status()
        out = []
        for v in r.json().get("voices", []):
            labels = v.get("labels") or {}
            out.append({"id": v["voice_id"], "name": v.get("name"), "accent": labels.get("accent"),
                        "language": labels.get("language"), "gender": labels.get("gender"), "preview": v.get("preview_url")})
        lang = language.split("-")[0]
        return sorted(out, key=lambda v: (lang not in f"{v['language']} {v['accent']}".lower(), v["name"] or ""))

    def synthesize(self, text, out, *, voice=None, language="es-ES", style=None):
        voice = voice or self.default_voice
        if not voice:
            raise TTSError("Selecciona una voz de ElevenLabs (ELEVENLABS_VOICE_ID o ajustes de proveedor)")
        st = style or {}
        body = {"text": text, "model_id": st.get("model_id", self.DEFAULT_MODEL),
                "voice_settings": {"stability": st.get("stability", 0.45), "similarity_boost": st.get("similarity", 0.8),
                                   "style": st.get("style", 0.25), "use_speaker_boost": True, "speed": st.get("speed", 1.0)}}
        if st.get("previous_text"):
            body["previous_text"] = st["previous_text"][-600:]
        if st.get("next_text"):
            body["next_text"] = st["next_text"][:600]
        if st.get("language_code"):
            body["language_code"] = st["language_code"]
        r = requests.post(f"{self.BASE}/text-to-speech/{voice}/with-timestamps", params={"output_format": "mp3_44100_192"},
                          headers={"xi-api-key": self.key, "content-type": "application/json"}, json=body, timeout=300)
        if r.status_code != 200:
            raise TTSError(f"ElevenLabs {r.status_code}: {r.text[:300]}")
        data = r.json()
        out = out.with_suffix(".mp3")
        out.write_bytes(base64.b64decode(data["audio_base64"]))
        al = data.get("alignment") or data.get("normalized_alignment") or {}
        words = chars_to_words(al.get("characters", []), al.get("character_start_times_seconds", []),
                               al.get("character_end_times_seconds", [])) if al else None
        return TTSResult(out, words, "provider" if words else "none", len(text), {"voice": voice})


class OpenAITTS(TTSProvider):
    name, price_key = "openai", "tts_per_1k_chars"
    URL = "https://api.openai.com/v1/audio/speech"

    def __init__(self, api_key: str, model: str = "gpt-4o-mini-tts"):
        self.key, self.model = api_key, model

    def synthesize(self, text, out, *, voice=None, language="es-ES", style=None):
        if len(text) > 4000:
            raise TTSError("texto > 4000 caracteres; el narrador divide por escena")
        st = style or {}
        instr = st.get("instructions") or ("Narrador de documental en español de España, castellano peninsular, "
                                           "tono cálido y cinematográfico, pausas naturales.")
        body = {"model": self.model, "input": text, "voice": voice or "onyx", "response_format": "wav", "instructions": instr}
        r = requests.post(self.URL, headers={"Authorization": f"Bearer {self.key}"}, json=body, timeout=300)
        if r.status_code != 200:
            raise TTSError(f"OpenAI TTS {r.status_code}: {r.text[:300]}")
        out = out.with_suffix(".wav")
        out.write_bytes(r.content)
        return TTSResult(out, None, "none", len(text), {"voice": body["voice"]})


class OpenAIAligner:
    """Word timestamps via OpenAI transcription (whisper-1, verbose_json, word granularity)."""
    name, price_key = "openai_asr", "asr_per_minute"
    URL = "https://api.openai.com/v1/audio/transcriptions"

    def __init__(self, api_key: str):
        self.key = api_key

    def align(self, audio: Path, language: str = "es") -> list[dict]:
        with open(audio, "rb") as f:
            r = requests.post(self.URL, headers={"Authorization": f"Bearer {self.key}"}, timeout=300,
                              files={"file": (audio.name, f)},
                              data={"model": "whisper-1", "response_format": "verbose_json", "language": language.split("-")[0],
                                    "timestamp_granularities[]": "word"})
        if r.status_code != 200:
            raise TTSError(f"OpenAI ASR {r.status_code}: {r.text[:300]}")
        return [{"w": w["word"], "start": round(w["start"], 3), "end": round(w["end"], 3)} for w in r.json().get("words", [])]


def estimate_word_timings(text: str, speech: list[tuple[float, float]], duration: float) -> list[dict]:
    """Offline fallback: distribute words over detected speech segments by
    character length. Approximate; used only when neither provider nor ASR
    timings exist, and reported as timing_source='estimated'."""
    words = text.split()
    if not words:
        return []
    segs = speech or [(0.0, duration)]
    total_speech = sum(e - s for s, e in segs)
    weights = [len(re.sub(r"\W", "", w)) + 1 for w in words]
    wsum = sum(weights)
    out, seg_i, t = [], 0, segs[0][0]
    for w, wt in zip(words, weights):
        d = total_speech * wt / wsum
        while seg_i < len(segs) - 1 and t + d > segs[seg_i][1] + 1e-6:
            seg_i += 1
            t = max(t, segs[seg_i][0])
        out.append({"w": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    return out


def available_tts(creds_or_settings) -> dict[str, TTSProvider]:
    """Accepts Credentials (phase 2) or Settings (phase 1 callers)."""
    import os
    p: dict[str, TTSProvider] = {}
    get = creds_or_settings.get if hasattr(creds_or_settings, "get") else None
    el = get("elevenlabs") if get else os.environ.get("ELEVENLABS_API_KEY", "")
    oa = get("openai") if get else getattr(creds_or_settings, "openai_api_key", "")
    if el:
        p["elevenlabs"] = ElevenLabsTTS(el, os.environ.get("ELEVENLABS_VOICE_ID", ""))
    if oa:
        p["openai"] = OpenAITTS(oa, os.environ.get("DV_OPENAI_TTS_MODEL", "gpt-4o-mini-tts"))
    return p


# Phase-1 compatibility (tts job handler)
def _legacy_synth(prov: TTSProvider, text, out, voice, language, instructions):
    return prov.synthesize(text, out, voice=voice, language=language, style={"instructions": instructions}).path
