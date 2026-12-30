"""Tests voix TTS + sous-titres, moteur simulé (aucun réseau/modèle)."""

import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from geoguessr_tips.cli import main as cli_main
from geoguessr_tips.models import load_tips
from geoguessr_tips.render import HEIGHT, WIDTH, render_frames
from geoguessr_tips.subtitles import (
    burned_subtitle_text,
    cues_estimated,
    cues_from_plan,
    cues_to_srt,
    format_timestamp,
    write_subtitles,
)
from geoguessr_tips.tts import (
    DEFAULT_VOICE_BY_LANGUAGE,
    VERIFIED_VOICES,
    build_narration,
    build_timeline_wav,
    resolve_voice_id,
    spoken_text,
    voice_credit,
    wav_duration,
)

DATA = Path(__file__).resolve().parents[1] / "data"


class FakeEngine:
    """Écrit un WAV silencieux de durée proportionnelle aux mots."""

    def __init__(self):
        self.calls = []

    def synthesize(self, text, voice_id, out_path, pauses=None):
        self.calls.append((text, voice_id))
        duration = 0.4 * len(text.split())
        rate = 22050
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(b"\x00\x00" * round(duration * rate))
        return wav_duration(out_path)


class TestVoiceRegistry(unittest.TestCase):
    def test_default_voices_are_verified_commercial(self):
        for language, voice_id in DEFAULT_VOICE_BY_LANGUAGE.items():
            self.assertIn(voice_id, VERIFIED_VOICES)
            self.assertEqual(VERIFIED_VOICES[voice_id].language, language)
            licence = VERIFIED_VOICES[voice_id].licence.lower()
            self.assertNotIn("nc", licence)
            self.assertNotIn("lessac", voice_credit(voice_id).lower())

    def test_french_credit_covers_both_datasets(self):
        credit = voice_credit("fr_FR-siwis-medium")
        self.assertIn("SIWIS", credit)
        self.assertIn("Hi-Fi", credit)
        self.assertIn("CC BY 4.0", credit)

    def test_resolve_voice_by_language_and_override(self):
        data = load_tips(DATA)
        fr = data.find("regions-france-phone-area-codes")
        en = data.find("two-countries-spain-portugal-street-signs")
        self.assertEqual(resolve_voice_id(fr), "fr_FR-siwis-medium")
        # Défaut anglais depuis le casting : Kokoro af_heart (lente).
        self.assertEqual(resolve_voice_id(en), "af_heart")
        self.assertEqual(resolve_voice_id(en, engine="piper"),
                         "en_US-ljspeech-medium")
        self.assertEqual(resolve_voice_id(en, "custom-voice"), "custom-voice")


class TestSpokenText(unittest.TestCase):
    def test_foreign_words_get_pronunciation_hints(self):
        spoken = spoken_text('"Saída" with an accent — Portuguese.', "en")
        self.assertIn("sah-ee-dah", spoken)
        self.assertNotIn('"', spoken)
        self.assertIn("cah-yeh", spoken_text('"Calle" on the sign', "en"))

    def test_french_area_codes_are_spelled_out(self):
        spoken = spoken_text("01 : Paris. 04 : le sud-est.", "fr")
        self.assertIn("zéro un", spoken)
        self.assertIn("zéro quatre", spoken)

    def test_geoguessr_and_slash(self):
        self.assertIn("Geo Guesser", spoken_text("One GeoGuessr tip", "en"))
        self.assertIn("or", spoken_text("Calle / salida = Spain", "en"))


class TestNarrationPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)

    def test_durations_follow_audio_plus_pause_and_cache(self):
        tip = self.data.find("two-countries-spain-portugal-street-signs")
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            engine = FakeEngine()
            plan = build_narration(tip, engine, "en_US-ljspeech-medium",
                                   cache, pause_seconds=0.35)
            # scènes + un récap par catégorie + CTA, une frame par segment
            expected = len(tip.scenes) + len(tip.recap_table) + 1
            self.assertEqual(len(plan.segments), expected)
            self.assertEqual(len(plan.frame_durations), expected)
            for segment in plan.segments:
                self.assertAlmostEqual(
                    segment.frame_duration,
                    segment.audio_duration + 0.35, places=6)
                self.assertTrue(segment.audio_path.is_file())
            starts = [s.start for s in plan.segments]
            self.assertEqual(starts, sorted(starts))
            self.assertAlmostEqual(plan.total_duration,
                                   sum(plan.frame_durations), places=6)
            # Deuxième passage : tout vient du cache, aucun nouvel appel.
            calls = len(engine.calls)
            build_narration(tip, engine, "en_US-ljspeech-medium",
                            cache, pause_seconds=0.35)
            self.assertEqual(len(engine.calls), calls)

    def test_timeline_wav_matches_total_duration(self):
        tip = self.data.find("regions-france-phone-area-codes")
        with tempfile.TemporaryDirectory() as tmp:
            plan = build_narration(tip, FakeEngine(), "fr_FR-siwis-medium",
                                   Path(tmp) / "cache")
            timeline = build_timeline_wav(plan, Path(tmp) / "voice.wav")
            self.assertAlmostEqual(wav_duration(timeline),
                                   plan.total_duration, delta=0.01)
            with wave.open(str(timeline), "rb") as wav:
                self.assertEqual(wav.getframerate(), 44100)
                self.assertEqual(wav.getnchannels(), 2)


class TestSubtitles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)

    def test_timestamp_format(self):
        self.assertEqual(format_timestamp(0), "00:00:00,000")
        self.assertEqual(format_timestamp(65.432), "00:01:05,432")
        self.assertEqual(format_timestamp(3661.5), "01:01:01,500")

    def test_srt_from_plan_english_tip_single_file(self):
        tip = self.data.find("two-countries-spain-portugal-street-signs")
        with tempfile.TemporaryDirectory() as tmp:
            plan = build_narration(tip, FakeEngine(), "en_US-ljspeech-medium",
                                   Path(tmp) / "cache")
            primary, english = cues_from_plan(tip, plan)
            self.assertIsNone(english)
            self.assertEqual(len(primary),
                             len(tip.scenes) + len(tip.recap_table) + 1)
            srt = cues_to_srt(primary)
            self.assertIn("Spain or Portugal?", srt)
            self.assertIn("00:00:00,000 -->", srt)
            paths = write_subtitles(tip, Path(tmp) / "out", primary, english)
            self.assertEqual([p.name for p in paths], [f"{tip.id}.srt"])

    def test_srt_french_tip_has_english_file(self):
        tip = self.data.find("regions-france-phone-area-codes")
        with tempfile.TemporaryDirectory() as tmp:
            plan = build_narration(tip, FakeEngine(), "fr_FR-siwis-medium",
                                   Path(tmp) / "cache")
            primary, english = cues_from_plan(tip, plan)
            self.assertIsNotNone(english)
            self.assertIn("Paris", cues_to_srt(english))
            self.assertIn("sud-est", cues_to_srt(primary))
            # Le CTA français a sa traduction anglaise dans les données.
            self.assertIn("follow to get", cues_to_srt(english))
            paths = write_subtitles(tip, Path(tmp) / "out", primary, english)
            self.assertEqual(len(paths), 2)
            self.assertTrue(paths[1].name.endswith(".en.srt"))

    def test_burned_subtitle_is_english_for_regions(self):
        tip = self.data.find("regions-france-phone-area-codes")
        scene = tip.scenes[0]
        self.assertEqual(
            burned_subtitle_text(tip, scene.voiceover, scene.subtitle_en),
            scene.subtitle_en)

    def test_estimated_cues_cover_target_duration(self):
        tip = self.data.find("regions-france-phone-area-codes")
        primary, english = cues_estimated(tip)
        self.assertIsNotNone(english)
        self.assertAlmostEqual(primary[-1].end,
                               tip.duration_seconds_target, places=6)


class TestVoicedRenderAndCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)

    def test_voiced_frames_include_recap_and_cta(self):
        tip = self.data.find("two-countries-spain-portugal-street-signs")
        with tempfile.TemporaryDirectory() as tmp:
            plan = build_narration(tip, FakeEngine(), "en_US-ljspeech-medium",
                                   Path(tmp) / "cache")
            subtitles = [
                burned_subtitle_text(tip, s.text, s.subtitle_en)
                for s in plan.segments
            ]
            frames = render_frames(
                tip, Path(tmp) / "out", Path(tmp) / "cache",
                durations=plan.frame_durations,
                subtitle_texts=subtitles, voiced=True)
            # Roulette animée en sous-frames + indices + récap + CTA ;
            # la durée totale reste celle du plan de narration.
            roulette = [f for f in frames if f.label == "flag_roulette"]
            self.assertGreaterEqual(len(roulette), 12)
            # + stickers pop des indices + 2 lignes récap + CTA.
            clue_frames = [f for f in frames
                           if f.label not in ("flag_roulette", "recap", "cta")]
            self.assertGreater(len(clue_frames), len(tip.scenes) - 1)
            self.assertEqual(len(frames),
                             len(roulette) + len(clue_frames) + 2 + 1)
            self.assertEqual([f.label for f in frames].count("recap"), 2)
            self.assertAlmostEqual(sum(f.duration for f in frames),
                                   plan.total_duration, delta=0.05)
            self.assertEqual(frames[-1].label, "cta")
            from PIL import Image
            for frame in frames:
                with Image.open(frame.path) as image:
                    self.assertEqual(image.size, (WIDTH, HEIGHT))

    def test_cli_no_voice_unchanged_and_writes_srt(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            code = cli_main([
                "render", "regions-france-phone-area-codes",
                "--data", str(DATA),
                "--out", str(out),
                "--cache", str(Path(tmp) / "cache"),
                "--no-voice", "--frames-only",
            ])
            self.assertEqual(code, 0)
            self.assertTrue((out / "regions-france-phone-area-codes.srt").is_file())
            self.assertTrue(
                (out / "regions-france-phone-area-codes.en.srt").is_file())
            self.assertFalse((out / "voice.wav").exists())
            frames = sorted(out.glob("frame_*.png"))
            self.assertEqual(len(frames), 4)  # 3 scènes + récap, comme avant


if __name__ == "__main__":
    unittest.main()
