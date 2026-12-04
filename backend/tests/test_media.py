from dertevideos.media import analysis, probe, qc
from dertevideos.media.render import AssetRef, build_render_plan, run_render
from dertevideos.media.subtitles import build_ass, build_srt, cues_from_script
from dertevideos.timeline import Clip, Cue, Settings, SubtitleStyle, Timeline, Track


def test_probe_kinds(media):
    v = probe.probe(media["talk"])
    assert v.kind == "video" and v.width == 1280 and v.height == 720 and v.has_audio and abs(v.duration_s - 6) < 0.1
    assert v.fps == 30
    b = probe.probe(media["broll"])
    assert b.kind == "video" and not b.has_audio
    i = probe.probe(media["image"])
    assert i.kind == "image" and i.duration_s is None
    a = probe.probe(media["music"])
    assert a.kind == "audio" and a.width is None


def test_quality_class():
    assert probe.quality_class(1080, 1920) == "1080p"
    assert probe.quality_class(3840, 2160) == "native_4k"
    assert probe.quality_class(1280, 720) == "720p"
    assert probe.quality_class(640, 360) == "sd"


def test_silence_and_speech(media):
    sil = analysis.detect_silences(media["talk"], duration=6.0)
    assert len(sil) == 1
    s, e = sil[0]
    assert 1.9 < s < 2.2 and 3.3 < e < 3.7
    seg = analysis.speech_segments(6.0, sil)
    assert len(seg) == 2 and seg[0][0] == 0.0 and seg[1][1] == 6.0


def test_scene_detection(media):
    cuts = analysis.detect_scenes(media["broll"])
    assert any(1.9 < c < 2.15 for c in cuts), cuts
    shots = analysis.shots_from_cuts(4.0, cuts)
    assert len(shots) >= 2


def test_subtitles_ass_and_srt():
    cues = cues_from_script("Esto es una prueba. Los subtítulos se reparten por longitud del texto.", 0, 6)
    assert cues[0].start == 0 and abs(cues[-1].end - 6) < 0.01
    ass = build_ass(cues, SubtitleStyle(), 1080, 1920, "9:16")
    assert "PlayResY: 1920" in ass and "Dialogue:" in ass
    # 9:16 bottom margin = 20% of height
    assert ",384,1" in ass.splitlines()[[i for i, l in enumerate(ass.splitlines()) if l.startswith("Style:")][0]]
    srt = build_srt([Cue(start=1.5, end=3.25, text="Hola")])
    assert "00:00:01,500 --> 00:00:03,250" in srt


def _refs(media):
    out = {}
    for name, kind in (("talk", "video"), ("broll", "video"), ("image", "image"), ("music", "audio"), ("voice", "audio")):
        info = probe.probe(media[name])
        out[name] = AssetRef(id=name, path=media[name], kind=kind, has_audio=info.has_audio, width=info.width,
                             height=info.height, duration_s=info.duration_s)
    return out


def test_full_render_vertical_with_subs_music_voice(media, tmp_path):
    tl = Timeline(settings=Settings(aspect="9:16", resolution="1080p", fps=30))
    tl.main.clips = [Clip(asset_id="talk", in_s=0.5, out_s=2.0), Clip(asset_id="broll", in_s=0, out_s=1.5),
                     Clip(asset_id="image", in_s=0, out_s=1.0, fit="contain")]
    tl.tracks.append(Track(id="A1", kind="audio", role="voiceover", clips=[Clip(asset_id="voice", start=0.5, in_s=0, out_s=2)]))
    tl.tracks.append(Track(id="A2", kind="audio", role="music", clips=[Clip(asset_id="music", start=0, in_s=0, out_s=4, volume=0.5)]))
    tl.cues = [Cue(start=0, end=2, text="Primer subtítulo"), Cue(start=2, end=4, text="Segundo")]
    plan = build_render_plan(tl, _refs(media), "out.mp4")
    assert plan.duration == 4.0 and (plan.width, plan.height) == (1080, 1920)
    assert plan.quality_report["native"] is False  # 720p and 1080p sources upscaled to 1080x1920 short side 1080? talk is 720p
    assert "talk" in [s["asset_id"] for s in plan.quality_report["sources"]]
    progress = []
    out = run_render(plan, tmp_path / "w", on_progress=progress.append)
    info = probe.probe(out)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio and abs(info.duration_s - 4.0) < 0.1
    assert progress and max(progress) > 0.5
    report = qc.run_qc(out, {"width": 1080, "height": 1920, "fps": 30, "duration": 4.0})
    assert report["measured"]["integrated_lufs"] is not None
    assert all(f["code"] not in ("resolution", "fps", "audio_missing", "clipping") for f in report["findings"]), report


def test_render_rejects_out_of_range_clip(media):
    import pytest
    from dertevideos.media.render import RenderError
    tl = Timeline()
    tl.main.clips = [Clip(asset_id="broll", in_s=0, out_s=9)]
    with pytest.raises(RenderError):
        build_render_plan(tl, _refs(media), "x.mp4")


def test_qc_detects_black_and_wrong_resolution(media, tmp_path):
    out = tmp_path / "black.mp4"
    import subprocess
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:size=640x360:rate=30:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out)], check=True)
    r = qc.run_qc(out, {"width": 1080, "height": 1920, "fps": 30, "duration": 2})
    codes = {f["code"] for f in r["findings"]}
    assert {"resolution", "black_frames", "audio_missing"} <= codes
    assert not r["passed"] and r["score"] < 60
