"""Tests refonte two-countries : deux colonnes, tableau récap, drapeaux."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from geoguessr_tips.graphics import flag_image
from geoguessr_tips.models import build_description, load_tips, validate
from geoguessr_tips.render import (
    BACKGROUND_VARIANTS,
    _sticker,
    _two_countries_background,
    render_frames,
    render_recap_frame,
    render_scene_frame,
)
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

    def test_voiced_frames_pop_and_complete_table(self):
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

    def test_recap_table_complete_with_spoken_row_highlighted(self):
        # Tableau entier dès le premier segment (pas de « · · · ») :
        # ligne parlée jaune, autre ligne blanche mais déjà visible.
        with tempfile.TemporaryDirectory() as tmp:
            step0 = render_recap_frame(
                self.tip, 8, index=6, subtitle_text="Tip one",
                voiced=True, cache_dir=Path(tmp), recap_step=0).convert("RGB")
            step1 = render_recap_frame(
                self.tip, 8, index=7, subtitle_text="Tip two",
                voiced=True, cache_dir=Path(tmp), recap_step=1).convert("RGB")
        self.assertEqual(step0.size, (1080, 1920))
        row1, row2 = 694 + 135, 978 + 135  # centres verticaux des lignes
        self.assertEqual(step0.getpixel((60, row1)), (255, 205, 40))
        self.assertEqual(step0.getpixel((60, row2)), (255, 255, 255))
        self.assertEqual(step1.getpixel((60, row1)), (255, 255, 255))
        self.assertEqual(step1.getpixel((60, row2)), (255, 205, 40))

    def test_official_flag_rasterized_4x3_without_black_padding(self):
        # Régression : l'ancien scale ffmpeg laissait des bandes
        # transparentes devenues noires (drapeaux écrasés).
        with tempfile.TemporaryDirectory() as tmp:
            svg_dir = Path(tmp) / "flags" / "flag-icons-7.10.0" / "4x3"
            svg_dir.mkdir(parents=True)
            (svg_dir / "es.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" '
                'viewBox="0 0 640 480"><rect width="640" height="480" '
                'fill="#c60b1e"/><rect y="120" width="640" height="240" '
                'fill="#ffc400"/></svg>')
            flag = flag_image("ES", 168, 126, Path(tmp)).convert("RGBA")
        self.assertEqual(flag.size, (168, 126))
        self.assertGreater(flag.getpixel((84, 8))[0], 150)   # rouge, pas noir
        self.assertGreater(flag.getpixel((84, 63))[1], 150)  # jaune central
        self.assertGreater(flag.getpixel((84, 118))[0], 150)


    def test_background_variants_render(self):
        scene = [sc for sc in self.tip.scenes
                 if sc.visual == "sign_saida"][0]
        images = [render_scene_frame(
            self.tip, scene, 5, 8, Path("cache"), voiced=True,
            background_variant=variant) for variant in BACKGROUND_VARIANTS]
        for image in images:
            self.assertEqual(image.size, (1080, 1920))
        self.assertNotEqual(list(images[0].getdata()),
                            list(images[1].getdata()))
        self.assertNotEqual(list(images[0].getdata()),
                            list(images[2].getdata()))

    def test_background_planisphere_pins_dashed_arc(self):
        # Fond retenu : planisphère en points + deux pins (turquoise /
        # jaune) reliés en tirets dans la zone basse.
        bg = _two_countries_background().convert("RGB")
        self.assertEqual(bg.size, (1080, 1920))
        # Pins présents en bas à gauche (turquoise) et à droite (jaune).
        r, g, b = bg.getpixel((122, 1677))
        self.assertGreater(g, 120)
        self.assertGreater(b, 100)
        r, g, b = bg.getpixel((922, 1677))
        self.assertGreater(r, 180)
        self.assertGreater(g, 130)
        self.assertLess(b, 110)
        # Points de continents : des pixels turquoise atténués existent
        # dans la zone du planisphère.
        turquoise = sum(
            1 for x in range(0, 1080, 4) for y in range(280, 1300, 4)
            if bg.getpixel((x, y))[2] > bg.getpixel((x, y))[0] + 18)
        self.assertGreater(turquoise, 200)

    def test_sticker_contains_whole_photo(self):
        # Photo paysage : contenue entière, jamais rognée en hauteur.
        source = Image.new("RGB", (960, 574), (200, 30, 30))
        sticker = _sticker(source, angle=0)
        self.assertLessEqual(sticker.width, 560)
        self.assertLess(sticker.height, sticker.width)


if __name__ == "__main__":
    unittest.main()
