"""Mixage musique sous la voix : gain mesuré, assemblage, crédit."""

import shutil
import subprocess
from pathlib import Path

import pytest

from geoguessr_tips.cli import build_parser, resolve_music
from geoguessr_tips.models import build_description, load_tips
from geoguessr_tips.render import Frame
from geoguessr_tips.video import MusicMix, assemble_video, music_gain_db


def test_music_gain_places_music_under_voice():
    # Voix moyenne -18 dB, musique moyenne -11,4 dB, cible 23 dB dessous
    # (défaut validé à l’écoute par Jean-Guy le 2026-12-30).
    assert music_gain_db(-18.0, -11.4, 23.0) == pytest.approx(-29.6)
    assert MusicMix(path=Path("wallpaper.mp3")).under_voice_db == 23.0


def test_negative_under_voice_db_rejected():
    # Incident 2026-12-31 : -23 passé au lieu de 23 = musique
    # 23 dB au-dessus de la voix. Refusé partout.
    with pytest.raises(ValueError):
        MusicMix(path=Path("wallpaper.mp3"), under_voice_db=-23.0)
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            ["render", "x", "--music-under-voice-db", "-23"])


def test_default_music_applies_without_manual_option(tmp_path: Path):
    # Sans --music ni --no-music : Wallpaper du cache, 23 dB sous
    # la voix, crédit par défaut. C'est le comportement de tous
    # les rendus, aucune option manuelle requise.
    cache = tmp_path / "cache"
    (cache / "music").mkdir(parents=True)
    (cache / "music" / "wallpaper.mp3").write_bytes(b"fake")
    args = build_parser().parse_args(
        ["render", "x", "--cache", str(cache)])
    music = resolve_music(args)
    assert music is not None
    assert music.path == cache / "music" / "wallpaper.mp3"
    assert music.under_voice_db == 23.0
    assert "Wallpaper" in (music.credit or "")


def test_no_music_opt_out_and_missing_default(tmp_path: Path):
    args = build_parser().parse_args(["render", "x", "--no-music"])
    assert resolve_music(args) is None
    # Cache sans la piste par défaut : pas d'échec, rendu sans musique.
    args = build_parser().parse_args(
        ["render", "x", "--cache", str(tmp_path / "vide")])
    assert resolve_music(args) is None


def test_description_includes_music_credit():
    tip = load_tips(Path("data")).find(
        "two-countries-spain-portugal-street-signs")
    credit = ('Music: "Wallpaper" Kevin MacLeod (incompetech.com), '
              "CC BY 4.0")
    assert credit in build_description(tip, music_credit=credit)
    assert "Wallpaper" not in build_description(tip)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_assemble_with_music_keeps_duration(tmp_path: Path):
    # Frame PNG minimale via Pillow, voix et musique synthétiques.
    from PIL import Image

    frame_path = tmp_path / "frame.png"
    Image.new("RGB", (108, 192), (20, 20, 20)).save(frame_path)
    voice = tmp_path / "voice.wav"
    music = tmp_path / "music.wav"
    for path, freq in ((voice, 440), (music, 220)):
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi",
             "-i", f"sine=frequency={freq}:duration=2",
             "-ar", "44100", str(path)],
            check=True, capture_output=True)
    out = tmp_path / "out.mp4"
    assemble_video(
        [Frame(path=frame_path, duration=2.0, label="test")],
        out, audio_path=voice,
        music=MusicMix(path=music, start_seconds=0.0),
    )
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(out)],
        check=True, capture_output=True, text=True)
    assert float(probe.stdout.strip()) == pytest.approx(2.0, abs=0.2)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")
def test_assemble_many_subframes_keeps_timing(tmp_path: Path):
    # Ouverture à 30 fps : ~260 sous-frames. L'ancien assemblage
    # (une entrée ffmpeg par frame) explosait la mémoire (OOM
    # 2026-12-31) ; le démuxeur concat garde les timings exacts.
    from PIL import Image

    frames = []
    for i in range(90):
        path = tmp_path / f"f{i:03d}.png"
        Image.new("RGB", (108, 192), (i * 2, 0, 0)).save(path)
        frames.append(Frame(path=path, duration=1 / 30, label="open"))
    for name, color, duration in (("green", (0, 200, 0), 1.5),
                                  ("blue", (0, 0, 200), 2.0)):
        path = tmp_path / f"{name}.png"
        Image.new("RGB", (108, 192), color).save(path)
        frames.append(Frame(path=path, duration=duration, label=name))
    out = tmp_path / "out.mp4"
    assemble_video(frames, out)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(out)],
        check=True, capture_output=True, text=True)
    assert float(probe.stdout.strip()) == pytest.approx(6.5, abs=0.1)
    # Couleurs aux bons instants : sous-frames, puis frames longues.
    for at, expected in ((3.5, (0, 200, 0)), (5.5, (0, 0, 200))):
        shot = tmp_path / "shot.png"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i",
             str(out), "-frames:v", "1", str(shot)],
            check=True, capture_output=True)
        pixel = Image.open(shot).convert("RGB").getpixel((54, 96))
        assert all(abs(a - b) < 12 for a, b in zip(pixel, expected))
