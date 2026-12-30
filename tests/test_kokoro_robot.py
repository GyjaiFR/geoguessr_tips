"""Tests Kokoro (moteur simulé) + validation robot optionnelle.

Aucun réseau ni modèle réel : sherpa_onnx et piper_phonemize sont simulés
dans sys.modules, atelier-commun est simulé (CLI et import) ou absent.
"""

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from geoguessr_tips import robot
from geoguessr_tips.cli import main as cli_main
from geoguessr_tips.models import load_tips
from geoguessr_tips.tts import (
    KOKORO_DEFAULT_SPEED,
    KOKORO_MODEL_NAME,
    KokoroEngine,
    TtsError,
    phonemize_mixed,
    kokoro_model_dir,
    resolve_engine_voice,
    sentence_pause,
    split_sentences,
    spoken_text,
    voice_credit,
    wav_duration,
)

DATA = Path(__file__).resolve().parents[1] / "data"


class TestResolveEngineVoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)
        cls.en = cls.data.find("two-countries-spain-portugal-street-signs")
        cls.fr = cls.data.find("regions-france-phone-area-codes")

    def test_defaults_kokoro_en_piper_fr(self):
        self.assertEqual(resolve_engine_voice(self.en), ("kokoro", "af_heart"))
        self.assertEqual(resolve_engine_voice(self.fr),
                         ("piper", "fr_FR-siwis-medium"))

    def test_piper_still_available_in_english(self):
        self.assertEqual(resolve_engine_voice(self.en, engine="piper"),
                         ("piper", "en_US-ljspeech-medium"))

    def test_kokoro_french_not_default_but_explicit_possible(self):
        with self.assertRaises(TtsError):
            resolve_engine_voice(self.fr, engine="kokoro")
        self.assertEqual(
            resolve_engine_voice(self.fr, voice_override="ff_siwis"),
            ("kokoro", "ff_siwis"))

    def test_voice_infers_engine_and_conflict_errors(self):
        self.assertEqual(
            resolve_engine_voice(self.en, voice_override="bf_emma"),
            ("kokoro", "bf_emma"))
        with self.assertRaises(TtsError):
            resolve_engine_voice(self.en, engine="piper",
                                 voice_override="af_heart")

    def test_kokoro_credit_apache(self):
        credit = voice_credit("af_heart", "kokoro")
        self.assertIn("Kokoro-82M", credit)
        self.assertIn("Apache-2.0", credit)
        self.assertIn("af_heart", credit)
        self.assertIn("SIWIS", voice_credit("ff_siwis", "kokoro"))


class TestKokoroProsody(unittest.TestCase):
    def test_split_and_pauses_in_casting_range(self):
        sentences = split_sentences(
            "Spain or Portugal? You have three seconds per street. Spain.")
        self.assertEqual(len(sentences), 3)
        pauses = [sentence_pause(s) for s in sentences]
        self.assertEqual(pauses, [0.6, 0.5, 0.45])
        self.assertTrue(all(0.4 <= p <= 0.6 for p in pauses))

    def test_foreign_words_kept_for_kokoro_respelt_for_piper(self):
        text = '"Calle" on the sign, "rua" in Portuguese.'
        self.assertIn("Calle", spoken_text(text, "en", engine="kokoro"))
        self.assertNotIn("cah-yeh", spoken_text(text, "en", engine="kokoro"))
        self.assertIn("cah-yeh", spoken_text(text, "en", engine="piper"))

    def test_default_speed_is_locked_casting_version(self):
        # af_heart 0,90 verrouillée le 2026-12-30 (n°02 tour 3).
        self.assertEqual(KOKORO_DEFAULT_SPEED, 0.90)


def fake_modules(calls):
    """Faux sherpa_onnx + piper_phonemize enregistrant les appels."""
    sherpa = types.ModuleType("sherpa_onnx")

    class GenerationConfig:
        pass

    class FakeTts:
        sample_rate = 24000

        def generate(self, text, gen):
            calls.append((gen.sid, gen.speed, gen.phoneme_codepoints))
            return types.SimpleNamespace(samples=[0.5] * 2400)  # 0,1 s

    sherpa.GenerationConfig = GenerationConfig
    sherpa.OfflineTtsConfig = lambda **kw: kw
    sherpa.OfflineTtsModelConfig = lambda **kw: kw
    sherpa.OfflineTtsKokoroModelConfig = lambda **kw: kw
    sherpa.OfflineTts = lambda config: FakeTts()

    phonemize = types.ModuleType("piper_phonemize")
    phonemize.phonemize_espeak = (
        lambda text, voice: [[c for c in text if c.isalpha()]])
    return {"sherpa_onnx": sherpa, "piper_phonemize": phonemize}


def make_fake_model(cache: Path) -> Path:
    model_dir = cache / "tts" / "kokoro" / KOKORO_MODEL_NAME
    model_dir.mkdir(parents=True)
    for name in ("model.onnx", "voices.bin", "tokens.txt",
                 "lexicon-us-en.txt", "lexicon-zh.txt"):
        (model_dir / name).write_bytes(b"fake")
    return model_dir


class TestKokoroEngineSimulated(unittest.TestCase):
    def test_synthesize_sentences_pauses_speed_and_peak(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            make_fake_model(cache)
            engine = KokoroEngine(cache)  # speed 0,90 par défaut
            out = Path(tmp) / "out.wav"
            with mock.patch.dict(sys.modules, fake_modules(calls)):
                duration = engine.synthesize(
                    "Spain or Portugal? Spain.", "af_heart", out,
                    pauses=[0.6, 0.0])
            # 2 phrases de 0,1 s + pause planifiée 0,6 s.
            self.assertAlmostEqual(duration, 0.8, delta=0.01)
            # Clause 1 anormalement rapide (3 mots en 0,1 s simulés) :
            # régénérée au plancher de vitesse par la régularisation
            # du débit, d'où 3 appels.
            self.assertEqual([c[0] for c in calls], [3, 3, 3])
            self.assertEqual([c[1] for c in calls], [0.90, 0.72, 0.90])
            self.assertTrue(all(c[2] for c in calls))  # codepoints remplis
            with wave.open(str(out), "rb") as wav:
                self.assertEqual(wav.getframerate(), 24000)
                frames = wav.readframes(wav.getnframes())
            import array
            samples = array.array("h")
            samples.frombytes(frames)
            peak = max(abs(s) for s in samples) / 32767
            self.assertAlmostEqual(peak, 0.89, delta=0.01)  # −1 dB

    def test_phonemize_mixed_foreign_words_in_their_language(self):
        seen = []

        def fake_phonemize(text, voice):
            seen.append((text, voice))
            return [[voice]]

        with mock.patch("geoguessr_tips.tts._phonemize_espeak",
                        fake_phonemize):
            phonemize_mixed("Calle and salida, rua and saída.", "en-us")
        voices = [voice for _text, voice in seen]
        self.assertEqual(voices.count("es"), 2)   # calle, salida
        self.assertEqual(voices.count("pt"), 2)   # rua, saída
        self.assertIn("en-us", voices)

    def test_phonemize_mixed_local_fallback_without_common_project(self):
        # Sans atelier-commun découvrable, le repli local synchronisé
        # donne le même résultat que le mécanisme commun.
        from geoguessr_tips import tts

        def fake_phonemize(text, voice):
            return [[voice]]

        text = "Calle and salida, rua and saída."
        with mock.patch("geoguessr_tips.tts._phonemize_espeak",
                        fake_phonemize):
            common_result = phonemize_mixed(text, "en-us")
            with mock.patch.object(tts, "_common_prononciation", None):
                local_result = phonemize_mixed(text, "en-us")
        self.assertEqual(common_result, local_result)

    def test_missing_model_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = KokoroEngine(Path(tmp) / "cache")
            with mock.patch.dict(sys.modules, fake_modules([])):
                with self.assertRaises(TtsError) as ctx:
                    engine.synthesize("Spain.", "af_heart",
                                      Path(tmp) / "out.wav")
            self.assertIn("--download-voices", str(ctx.exception))
            self.assertIsNone(kokoro_model_dir(Path(tmp) / "cache"))

    def test_unknown_voice_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = KokoroEngine(Path(tmp) / "cache")
            with self.assertRaises(TtsError):
                engine.synthesize("Spain.", "xx_nope", Path(tmp) / "o.wav")

    def test_cli_render_kokoro_missing_model_fails_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = cli_main([
                    "render", "two-countries-spain-portugal-street-signs",
                    "--data", str(DATA),
                    "--out", str(Path(tmp) / "out"),
                    "--cache", str(Path(tmp) / "cache"),
                    "--frames-only",
                ])
            self.assertEqual(code, 1)
            self.assertIn("--download-voices", stderr.getvalue())


class TestRobotOptional(unittest.TestCase):
    def _wav(self, tmp: str) -> Path:
        path = Path(tmp) / "voice.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(44100)
            wav.writeframes(b"\x00\x00" * 4410)
        return path

    def test_absent_atelier_commun_returns_none_with_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = self._wav(tmp)
            out_json = Path(tmp) / "voice.robot.json"
            env = {k: v for k, v in os.environ.items()
                   if k not in (robot.ENV_CMD, robot.ENV_HOME)}
            stdout = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(robot, "_candidate_homes",
                                      return_value=[Path(tmp) / "absent"]), \
                    mock.patch("shutil.which", return_value=None), \
                    contextlib.redirect_stdout(stdout):
                result = robot.score_voice_track(audio, "Spain.", "en",
                                                 out_json)
            self.assertIsNone(result)
            self.assertFalse(out_json.exists())
            self.assertIn("absent", stdout.getvalue())

    def test_fake_cli_scores_and_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = self._wav(tmp)
            script = Path(tmp) / "atelier-commun"
            script.write_text(
                "#!/bin/sh\n"
                "echo '{\"score\": 82, \"details\": {}}'\n")
            script.chmod(script.stat().st_mode | stat.S_IEXEC)
            out_json = Path(tmp) / "voice.robot.json"
            stdout = io.StringIO()
            with mock.patch.dict(os.environ,
                                 {robot.ENV_CMD: str(script)}), \
                    contextlib.redirect_stdout(stdout):
                result = robot.score_voice_track(audio, "Spain.", "en",
                                                 out_json)
            self.assertEqual(result["score"], 82)
            self.assertEqual(json.loads(out_json.read_text())["score"], 82)
            self.assertIn("82/100", stdout.getvalue())

    def test_fake_python_package_scores(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = self._wav(tmp)
            home = Path(tmp) / "atelier-commun"
            package = home / "src" / "atelier_commun" / "robot_check"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text(
                "def scorer(audio, texte, langue='en', asr=False,\n"
                "           whisper_local_only=False):\n"
                "    return {'score': 77, 'langue': langue, 'asr': asr,\n"
                "            'local_only': whisper_local_only}\n")
            out_json = Path(tmp) / "voice.robot.json"
            sys.modules.pop("atelier_commun.robot_check", None)
            sys.modules.pop("atelier_commun", None)
            with mock.patch.dict(os.environ, {robot.ENV_HOME: str(home)}), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = robot.score_voice_track(audio, "Spain.", "en",
                                                 out_json)
            self.assertEqual(result["score"], 77)
            self.assertTrue(result["asr"])
            self.assertTrue(result["local_only"])
            self.assertTrue(out_json.is_file())
            sys.modules.pop("atelier_commun.robot_check", None)
            sys.modules.pop("atelier_commun", None)

    def test_broken_checker_never_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = self._wav(tmp)
            with mock.patch.dict(
                    os.environ,
                    {robot.ENV_CMD: "/nonexistent/atelier-commun"}), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = robot.score_voice_track(
                    audio, "Spain.", "en", Path(tmp) / "voice.robot.json")
            self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
