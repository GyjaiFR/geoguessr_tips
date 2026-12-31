"""Tests variation des pauses (plages humaines, déterministe).

Référence : rapport stats-parole-humaine (2026-12-30) — frontière de
phrase médiane 350–800 ms, pause interne 150–450 ms, CV >= 0,30.
"""

import statistics
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from geoguessr_tips.models import load_tips
from geoguessr_tips.tts import (
    DEFAULT_PAUSE_POLICY,
    NO_PAUSE_VARIATION,
    build_narration,
    plan_clause_pauses,
    split_clauses,
    varied_pauses,
)

DATA = Path(__file__).resolve().parents[1] / "data"


def cv(values):
    return statistics.pstdev(values) / statistics.fmean(values)


class TestVariedPauses(unittest.TestCase):
    def test_bounds_respected_per_kind(self):
        for kind in ("sentence", "question", "comma", "clue", "scene"):
            _median, low, high = DEFAULT_PAUSE_POLICY.range_for(kind)
            values = varied_pauses([kind] * 200, seed="bornes")
            self.assertTrue(all(low <= v <= high for v in values), kind)

    def test_human_ranges_sentence_and_comma(self):
        sentence = varied_pauses(["sentence"] * 200, seed="plages")
        comma = varied_pauses(["comma"] * 200, seed="plages")
        self.assertTrue(0.50 <= statistics.median(sentence) <= 0.85)
        self.assertTrue(0.18 <= statistics.median(comma) <= 0.38)

    def test_sentence_and_scene_floors_audible(self):
        # Retour d'écoute 2026-12-30 : minimum entre phrases relevé.
        for kind in ("sentence", "question", "scene"):
            values = varied_pauses([kind] * 200, seed="plancher")
            self.assertGreaterEqual(min(values), 0.50, kind)

    def test_cv_at_least_030(self):
        kinds = (["sentence"] * 40 + ["question"] * 10
                 + ["comma"] * 30 + ["clue"] * 10 + ["scene"] * 10)
        values = varied_pauses(kinds, seed="cv")
        self.assertGreaterEqual(cv(values), 0.30)
        # Même sur le petit nombre de pauses d'une vidéo.
        small = varied_pauses(
            ["question", "clue", "sentence", "comma", "scene"] * 2,
            seed="two-countries-spain-portugal-street-signs")
        self.assertGreaterEqual(cv(small), 0.25)

    def test_reproducible_same_seed_different_other_seed(self):
        kinds = ["sentence", "comma", "scene", "question"] * 5
        first = varied_pauses(kinds, seed="tip-a")
        self.assertEqual(first, varied_pauses(kinds, seed="tip-a"))
        self.assertNotEqual(first, varied_pauses(kinds, seed="tip-b"))

    def test_disabled_policy_fixed_pauses(self):
        values = varied_pauses(["sentence", "question", "scene"],
                               seed="x", policy=NO_PAUSE_VARIATION)
        self.assertEqual(values, [0.5, 0.6, 0.5])

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            varied_pauses(["nope"], seed="x")


class TestSplitClauses(unittest.TestCase):
    def test_boundary_kinds(self):
        clauses = split_clauses(
            "Spain or Portugal? Clue one, the word for street. "
            "Calle, keep that one for Spain.")
        kinds = [kind for _clause, kind in clauses]
        self.assertEqual(
            kinds, ["question", "clue", "sentence", "clue", None])

    def test_opening_country_names_synthesized_as_one_clause(self):
        # Retour Jean-Guy 2026-12-31 : ouverture perçue ralentie,
        # « Poland » dit assez lentement. Les deux pays et l'amorce
        # « Today, » ne sont plus des clauses isolées d'un mot
        # (allongement final + pauses artificielles) ; les pauses
        # phrase/question validées restent.
        clauses = split_clauses(
            "Poland, Czechia. Do you know how to tell them apart? "
            "Today, two clues to help you find the geo meta.")
        self.assertEqual(
            clauses,
            [("Poland, Czechia.", "sentence"),
             ("Do you know how to tell them apart?", "question"),
             ("Today, two clues to help you find the geo meta.", None)])
        # Les amorces d'indice gardent leur pause « clue » validée.
        kinds = [kind for _c, kind in split_clauses(
            "Clue one, the word for street. Calle — keep that one "
            "for Spain.")]
        self.assertEqual(kinds[0], "clue")

    def test_plan_aligns_clauses_and_pauses(self):
        clauses, pauses = plan_clause_pauses(
            "Rua instead? Save that one for Portugal.", seed="tip")
        self.assertEqual(len(clauses), len(pauses))
        self.assertEqual(pauses[-1], 0.0)
        self.assertTrue(0.50 <= pauses[0] <= 0.90)


class FakeEngine:
    def __init__(self):
        self.calls = []

    def synthesize(self, text, voice_id, out_path, pauses=None):
        self.calls.append((text, pauses))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(24000)
            wav.writeframes(b"\x00\x00" * 24000)  # 1 s
        return 1.0


class TestBuildNarrationPauses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tip = load_tips(DATA).find(
            "two-countries-spain-portugal-street-signs")

    def test_scene_pauses_varied_and_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            plan = build_narration(self.tip, FakeEngine(), "af_heart",
                                   cache, engine_name="kokoro")
            pauses = [s.pause_duration for s in plan.segments]
            # Plancher scène 0,50 s, sauf respiration finale plafonnée.
            self.assertTrue(all(0.50 <= p <= 0.90 for p in pauses[:-1]))
            self.assertLessEqual(pauses[-1], 0.30)
            self.assertGreater(len(set(pauses)), 1)
            for segment in plan.segments:
                self.assertAlmostEqual(
                    segment.frame_duration,
                    segment.audio_duration + segment.pause_duration)
            plan2 = build_narration(self.tip, FakeEngine(), "af_heart",
                                    cache, engine_name="kokoro")
            self.assertEqual(
                pauses, [s.pause_duration for s in plan2.segments])
            self.assertEqual(
                [s.clause_pauses for s in plan.segments],
                [s.clause_pauses for s in plan2.segments])

    def test_explicit_pause_and_disabled_variation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            plan = build_narration(self.tip, FakeEngine(), "af_heart",
                                   cache, engine_name="kokoro",
                                   pause_seconds=0.35)
            self.assertTrue(all(s.pause_duration == 0.35
                                for s in plan.segments))
            plan = build_narration(self.tip, FakeEngine(), "af_heart",
                                   cache, engine_name="kokoro",
                                   pause_policy=NO_PAUSE_VARIATION)
            self.assertTrue(all(s.pause_duration == 0.5
                                for s in plan.segments))


if __name__ == "__main__":
    unittest.main()
