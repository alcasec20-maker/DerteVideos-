"""Timeline model and edit operations.

Phase 1 model (documented in ARCHITECTURE.md):
  * one primary video track `V1`, magnetic: clips play back to back in list
    order, so ripple editing is the natural behaviour;
  * any number of audio tracks with absolutely positioned clips
    (role: voiceover | music | sfx);
  * one subtitle track of timed cues.
Overlay video tracks, transitions and keyframes arrive in Phase 2; the schema
already reserves `transition_in` and `effects` on clips.
"""
from __future__ import annotations

import copy
import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Aspect = Literal["9:16", "16:9", "1:1", "4:5"]

ASPECT_RESOLUTIONS: dict[str, dict[str, tuple[int, int]]] = {
    "9:16": {"1080p": (1080, 1920), "4k": (2160, 3840), "720p": (720, 1280), "proxy": (540, 960)},
    "16:9": {"1080p": (1920, 1080), "4k": (3840, 2160), "720p": (1280, 720), "proxy": (960, 540)},
    "1:1": {"1080p": (1080, 1080), "4k": (2160, 2160), "720p": (720, 720), "proxy": (540, 540)},
    "4:5": {"1080p": (1080, 1350), "4k": (2160, 2700), "720p": (720, 900), "proxy": (540, 676)},
}


def _cid() -> str:
    return "c_" + uuid.uuid4().hex[:10]


class Clip(BaseModel):
    id: str = Field(default_factory=_cid)
    asset_id: str
    start: float = 0.0          # timeline position (audio tracks only; V1 is computed)
    in_s: float = 0.0           # source in point
    out_s: float                # source out point (for images: display duration)
    volume: float = 1.0
    fit: Literal["cover", "contain"] = "cover"
    label: str = ""
    transition_in: dict | None = None   # reserved (Phase 2)
    effects: list[dict] = Field(default_factory=list)  # reserved (Phase 2)

    @model_validator(mode="after")
    def _check(self):
        if self.in_s < 0 or self.out_s <= self.in_s:
            raise ValueError("clip out_s must be greater than in_s >= 0")
        if not 0 <= self.volume <= 4:
            raise ValueError("volume must be between 0 and 4")
        return self

    @property
    def duration(self) -> float:
        return self.out_s - self.in_s


class Track(BaseModel):
    id: str
    kind: Literal["video", "audio"]
    role: Literal["main", "voiceover", "music", "sfx"] = "main"
    clips: list[Clip] = Field(default_factory=list)
    muted: bool = False
    hidden: bool = False
    locked: bool = False


class Cue(BaseModel):
    id: str = Field(default_factory=lambda: "s_" + uuid.uuid4().hex[:8])
    start: float
    end: float
    text: str

    @model_validator(mode="after")
    def _check(self):
        if self.start < 0 or self.end <= self.start:
            raise ValueError("cue end must be after start")
        return self


class SubtitleStyle(BaseModel):
    enabled: bool = True
    font: str = "Inter"
    size_ratio: float = 0.055      # font size as a fraction of the short side
    primary_color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline: float = 3.0
    box: bool = False
    position: Literal["bottom", "center", "top"] = "bottom"
    uppercase: bool = False


class Settings(BaseModel):
    aspect: Aspect = "9:16"
    resolution: Literal["720p", "1080p", "4k"] = "1080p"
    fps: int = 30
    background: str = "#000000"

    @field_validator("fps")
    @classmethod
    def _fps(cls, v):
        if v not in (24, 25, 30, 50, 60):
            raise ValueError("fps must be one of 24, 25, 30, 50, 60")
        return v

    def size(self, override: str | None = None) -> tuple[int, int]:
        return ASPECT_RESOLUTIONS[self.aspect][override or self.resolution]


class Timeline(BaseModel):
    settings: Settings = Field(default_factory=Settings)
    tracks: list[Track] = Field(default_factory=lambda: [Track(id="V1", kind="video", role="main")])
    cues: list[Cue] = Field(default_factory=list)
    subtitle_style: SubtitleStyle = Field(default_factory=SubtitleStyle)

    @model_validator(mode="after")
    def _ensure_main(self):
        if not any(t.id == "V1" for t in self.tracks):
            self.tracks.insert(0, Track(id="V1", kind="video", role="main"))
        ids = [t.id for t in self.tracks]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate track ids")
        return self

    # ---------- queries ----------
    def track(self, track_id: str) -> Track:
        for t in self.tracks:
            if t.id == track_id:
                return t
        raise KeyError(f"track {track_id} not found")

    @property
    def main(self) -> Track:
        return self.track("V1")

    def main_layout(self) -> list[tuple[float, Clip]]:
        """(timeline_start, clip) for the magnetic main track."""
        t, out = 0.0, []
        for c in self.main.clips:
            out.append((t, c))
            t += c.duration
        return out

    @property
    def duration(self) -> float:
        """Programme length is defined by the main video track; audio beyond it is cut."""
        return round(sum(c.duration for c in self.main.clips), 3)

    def asset_ids(self) -> set[str]:
        return {c.asset_id for t in self.tracks for c in t.clips}


# ---------- edit operations (pure: return a new timeline) ----------

class EditError(ValueError):
    pass


def _clone(tl: Timeline) -> Timeline:
    return Timeline.model_validate(copy.deepcopy(tl.model_dump()))


def _writable(tl: Timeline, track_id: str) -> Track:
    try:
        tr = tl.track(track_id)
    except KeyError as e:
        raise EditError(str(e)) from e
    if tr.locked:
        raise EditError(f"la pista {track_id} está bloqueada")
    return tr


def _find(tr: Track, clip_id: str) -> int:
    for i, c in enumerate(tr.clips):
        if c.id == clip_id:
            return i
    raise EditError(f"clip {clip_id} no encontrado en {tr.id}")


def add_clip(tl: Timeline, track_id: str, clip: Clip, index: int | None = None) -> Timeline:
    tl = _clone(tl)
    tr = _writable(tl, track_id)
    if index is None:
        tr.clips.append(clip)
    else:
        tr.clips.insert(max(0, min(index, len(tr.clips))), clip)
    return tl


def remove_clip(tl: Timeline, track_id: str, clip_id: str) -> Timeline:
    tl = _clone(tl)
    tr = _writable(tl, track_id)
    del tr.clips[_find(tr, clip_id)]
    return tl


def move_clip(tl: Timeline, track_id: str, clip_id: str, new_index: int) -> Timeline:
    tl = _clone(tl)
    tr = _writable(tl, track_id)
    c = tr.clips.pop(_find(tr, clip_id))
    tr.clips.insert(max(0, min(new_index, len(tr.clips))), c)
    return tl


def trim_clip(tl: Timeline, track_id: str, clip_id: str, in_s: float | None = None, out_s: float | None = None,
              max_source: float | None = None) -> Timeline:
    tl = _clone(tl)
    tr = _writable(tl, track_id)
    i = _find(tr, clip_id)
    c = tr.clips[i]
    new_in = c.in_s if in_s is None else in_s
    new_out = c.out_s if out_s is None else out_s
    if max_source is not None:
        new_out = min(new_out, max_source)
    if new_out - new_in < 0.1:
        raise EditError("el clip resultante sería demasiado corto")
    tr.clips[i] = c.model_copy(update={"in_s": round(new_in, 3), "out_s": round(new_out, 3)})
    return tl


def split_clip(tl: Timeline, track_id: str, clip_id: str, at_timeline_s: float) -> Timeline:
    tl = _clone(tl)
    tr = _writable(tl, track_id)
    i = _find(tr, clip_id)
    c = tr.clips[i]
    if tr.id == "V1":
        start = dict((cl.id, s) for s, cl in tl.main_layout())[c.id]
    else:
        start = c.start
    offset = at_timeline_s - start
    if offset <= 0.05 or offset >= c.duration - 0.05:
        raise EditError("el punto de corte debe estar dentro del clip")
    a = c.model_copy(update={"out_s": round(c.in_s + offset, 3)})
    b = c.model_copy(update={"id": _cid(), "in_s": round(c.in_s + offset, 3),
                             "start": round(c.start + offset, 3) if tr.id != "V1" else 0.0})
    tr.clips[i:i + 1] = [a, b]
    return tl


def trim_timeline_start(tl: Timeline, seconds: float) -> Timeline:
    """Ripple-remove the first `seconds` of the programme (all tracks)."""
    if seconds <= 0:
        return _clone(tl)
    tl = _clone(tl)
    remaining = seconds
    new_main: list[Clip] = []
    for c in tl.main.clips:
        if remaining >= c.duration:
            remaining -= c.duration
            continue
        if remaining > 0:
            c = c.model_copy(update={"in_s": round(c.in_s + remaining, 3)})
            remaining = 0
        new_main.append(c)
    tl.main.clips = new_main
    for tr in tl.tracks:
        if tr.kind != "audio":
            continue
        kept = []
        for c in tr.clips:
            end = c.start + c.duration
            if end <= seconds:
                continue
            if c.start < seconds:
                cut = seconds - c.start
                c = c.model_copy(update={"in_s": round(c.in_s + cut, 3), "start": 0.0})
            else:
                c = c.model_copy(update={"start": round(c.start - seconds, 3)})
            kept.append(c)
        tr.clips = kept
    tl.cues = [cue.model_copy(update={"start": round(max(0, cue.start - seconds), 3), "end": round(cue.end - seconds, 3)})
               for cue in tl.cues if cue.end - seconds > 0.1]
    return tl


def fit_to_duration(tl: Timeline, target: float) -> Timeline:
    """Shorten the main track to `target` seconds by trimming clips proportionally
    from their tails (never below 0.5 s each). Lengthening is not attempted."""
    tl = _clone(tl)
    total = sum(c.duration for c in tl.main.clips)
    if target <= 0:
        raise EditError("la duración objetivo debe ser positiva")
    if total <= target:
        return tl
    excess = total - target
    shrinkable = sum(max(0.0, c.duration - 0.5) for c in tl.main.clips)
    if shrinkable < excess:
        raise EditError("no se puede acortar tanto sin eliminar clips")
    ratio = excess / shrinkable
    new = []
    for c in tl.main.clips:
        cut = max(0.0, c.duration - 0.5) * ratio
        new.append(c.model_copy(update={"out_s": round(c.out_s - cut, 3)}))
    tl.main.clips = new
    # drop audio/cues beyond the new end
    end = sum(c.duration for c in new)
    for tr in tl.tracks:
        if tr.kind == "audio":
            tr.clips = [c for c in tr.clips if c.start < end]
    tl.cues = [c for c in tl.cues if c.start < end]
    for cue in tl.cues:
        cue.end = min(cue.end, end)
    return tl
