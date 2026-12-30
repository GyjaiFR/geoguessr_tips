"""Tests sur les 4 exemples réels de data/tips.json + rendu de frames."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from geoguessr_tips.models import build_description, load_tips, validate
from geoguessr_tips.render import HEIGHT, WIDTH, render_frames, scene_durations

DATA = Path(__file__).resolve().parents[1] / "data" / "tips.json"


class TestRealExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)

    def test_four_examples_one_per_format(self):
        self.assertEqual(len(self.data.tips), 4)
        self.assertEqual(
            {t.format for t in self.data.tips},
            {"which_country", "two_countries_mixed", "game_elements", "regions"},
        )

    def test_real_data_is_valid(self):
        report = validate(self.data)
        self.assertEqual(report.errors, [], msg="\n".join(report.errors))

    def test_language_rules(self):
        for tip in self.data.tips:
            if tip.format == "regions":
                self.assertEqual(tip.subtitle_language, "en")
            else:
                self.assertEqual(tip.language, "en")

    def test_language_rule_is_enforced(self):
        broken = copy.deepcopy(self.data)
        broken.tips[0].language = "fr"  # which_country doit être en anglais
        report = validate(broken)
        self.assertFalse(report.ok)

    def test_nc_licence_is_rejected(self):
        broken = copy.deepcopy(self.data)
        broken.tips[0].images["sourced"][0]["licence"] = "CC BY-NC-SA 4.0"
        report = validate(broken)
        self.assertFalse(report.ok)

    def test_durations_sum_to_target(self):
        for tip in self.data.tips:
            self.assertAlmostEqual(
                sum(scene_durations(tip)), tip.duration_seconds_target, places=6
            )

    def test_attributions_contain_credits(self):
        tip = self.data.find("game-elements-yellow-plates-netherlands-uk")
        text = build_description(tip)
        self.assertIn("Rutger van der Maar", text)
        self.assertIn("CC BY 2.0", text)
        self.assertIn("plonkit.net", text)

    def test_render_frames_in_temp_dir(self):
        tip = self.data.find("regions-france-phone-area-codes")
        with tempfile.TemporaryDirectory() as tmp:
            frames = render_frames(tip, Path(tmp) / "out", Path(tmp) / "cache")
            self.assertEqual(len(frames), len(tip.scenes) + 1)  # + récap
            from PIL import Image

            for frame in frames:
                self.assertTrue(frame.path.is_file())
                with Image.open(frame.path) as image:
                    self.assertEqual(image.size, (WIDTH, HEIGHT))


if __name__ == "__main__":
    unittest.main()
