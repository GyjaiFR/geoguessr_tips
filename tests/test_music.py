"""Mixage musique sous la voix : gain mesuré, assemblage, crédit."""

import shutil
import subprocess
from pathlib import Path

import pytest

from geoguessr_tips.models import build_description, load_tips
from geoguessr_tips.render import Frame
from geoguessr_tips.video import MusicMix, assemble_video, music_gain_db


def test_music_gain_places_music_under_voice():
    # Voix moyenne -18 dB, musique moyenne -11,4 dB, cible 23 dB dessous
    # (défaut validé à l’écoute par Jean-Guy le 2026-12-30).
    assert music_gain_db(-18.0, -11.4, 23.0) == pytest.approx(-29.6)
    assert MusicMix(path=Path("wallpaper.mp3")).under_voice_db == 23.0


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
