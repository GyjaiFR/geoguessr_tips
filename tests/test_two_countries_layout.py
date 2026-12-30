"""Tests refonte two-countries : deux colonnes, tableau récap, drapeaux."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from geoguessr_tips.graphics import flag_image
from geoguessr_tips.models import build_description, load_tips, validate
from geoguessr_tips.render import render_frames, render_recap_frame
from geoguessr_tips.tts import segment_specs

DATA = Path(__file__).resolve().parents[1] / "data"


class TestTwoCountriesLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)
        cls.tip = cls.data.find("two-countries-spain-portugal-street-signs")

    def test_recap_table_data_and_segments(self):
        self.assertEqual(
            [(r.category, r.values) for r in self.tip.recap_table],
            [("Street signs", ["calle", "rua"]),
             ("Exit signs", ["salida", "saída"])])
        segments = segment_specs(self.tip)
        self.assertEqual([s.kind for s in segments],
                         ["scene"] * 5 + ["recap", "recap", "cta"])
        self.assertIn("Tip one, street signs", segments[5].text)
        self.assertIn("Tip two, exit signs", segments[6].text)
        self.assertTrue(validate(self.data).ok)

    def test_description_credits_official_flags(self):
        text = build_description(self.tip)
        self.assertIn("flag-icons", text)
        self.assertIn("MIT License", text)
        self.assertIn("Panayiotis Lipiridis", text)

    def test_flag_image_exact_size_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = flag_image("ES", 168, 126, Path(tmp))
            self.assertEqual(flag.size, (168, 126))

    def test_voiced_frames_pop_and_progressive_table(self):
        durations = [4.0] * 5 + [5.0, 5.0, 6.0]
        subtitles = [f"segment {i}" for i in range(len(durations))]
        with tempfile.TemporaryDirectory() as tmp:
            frames = render_frames(
                self.tip, Path(tmp) / "out", Path(tmp) / "cache",
                durations=durations, subtitle_texts=subtitles, voiced=True)
            labels = [f.label for f in frames]
            self.assertEqual(labels.count("recap"), 2)
            self.assertEqual(labels[-1], "cta")
            self.assertGreater(labels.count("street_sign_calle"), 1)
            self.assertAlmostEqual(sum(f.duration for f in frames),
                                   sum(durations), delta=0.05)
            recap_frames = [f for f in frames if f.label == "recap"]
            with Image.open(recap_frames[0].path) as a, \
                    Image.open(recap_frames[1].path) as b:
                self.assertEqual(a.size, (1080, 1920))
                self.assertNotEqual(list(a.getdata()), list(b.getdata()))

    def test_recap_table_frame_renders(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = render_recap_frame(
                self.tip, 8, index=6, subtitle_text="Tip one",
                voiced=True, cache_dir=Path(tmp), recap_step=0)
            self.assertEqual(image.size, (1080, 1920))


if __name__ == "__main__":
    unittest.main()
