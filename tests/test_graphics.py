"""Tests des visuels graphiques originaux (graphics.py) et de leur rendu."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from geoguessr_tips.graphics import (
    FORCED_GRAPHIC_VISUALS,
    _flatten_svg_path,
    calle_plaque,
    france_map,
    make_graphic,
    rua_plaque,
    salida_sign,
    saida_sign,
    shop_sign,
    split_locations,
    yellow_plates_comparison,
)
from geoguessr_tips.models import load_tips
from geoguessr_tips.render import HEIGHT, WIDTH, render_frames

DATA = Path(__file__).resolve().parents[1] / "data"
SIZE = (936, 750)


def _different_pixels(a: Image.Image, b: Image.Image) -> int:
    return sum(1 for pa, pb in zip(a.getdata(), b.getdata()) if pa != pb)


class TestGraphicsGeneration(unittest.TestCase):
    def test_each_graphic_generates_at_requested_size(self):
        makers = [
            salida_sign, saida_sign, shop_sign, calle_plaque, rua_plaque,
            split_locations, yellow_plates_comparison,
        ]
        for maker in makers:
            with self.subTest(maker=maker.__name__):
                image = maker(SIZE)
                self.assertEqual(image.size, SIZE)
                self.assertEqual(image.mode, "RGB")

    def test_saida_accent_makes_it_different_from_salida(self):
        self.assertGreater(
            _different_pixels(salida_sign(SIZE), saida_sign(SIZE)), 1000
        )

    def test_exit_signs_have_no_small_blue_text(self):
        # L'ancien petit texte bleu (pays/légende) a disparu : en-tête
        # et colonnes de la vidéo le disent déjà.
        for maker in (salida_sign, saida_sign):
            image = maker(SIZE)
            colors = set(image.getdata())
            self.assertNotIn((20, 52, 96), colors, maker.__name__)
            self.assertNotIn((190, 220, 255), colors, maker.__name__)

    def test_france_map_highlight_changes_by_scene(self):
        north = france_map(SIZE, {"01", "02", "03"})
        south = france_map(SIZE, {"04", "05"})
        self.assertEqual(north.size, SIZE)
        self.assertGreater(_different_pixels(north, south), 5000)

    def test_france_map_uses_cached_public_domain_svg(self):
        svg = (
            '<svg width="507" height="520">'
            '<path id="France-outline" d="M 100,60 L 400,60 L 430,300 '
            'C 420,420 300,480 220,470 L 110,420 Z"/></svg>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "Blank France map, no Departments.svg"
            svg_path.write_text(svg, encoding="utf-8")
            with_svg = france_map(SIZE, {"01", "02", "03"}, svg_path)
            schematic = france_map(SIZE, {"01", "02", "03"}, None)
            self.assertGreater(_different_pixels(with_svg, schematic), 1000)

    def test_svg_path_flattening(self):
        points = _flatten_svg_path("M 0,0 L 10,0 C 12,4 12,8 10,10 L 0,10 Z")
        self.assertGreater(len(points), 10)
        self.assertEqual(points[0], (0.0, 0.0))
        with self.assertRaises(ValueError):
            _flatten_svg_path("M 0,0 A 5,5 0 0 1 10,10")

    def test_dispatch_by_visual_id(self):
        for visual in FORCED_GRAPHIC_VISUALS:
            with self.subTest(visual=visual):
                self.assertIsNotNone(make_graphic(visual, SIZE))
        self.assertIsNone(make_graphic("location_360", SIZE))
        self.assertIsNone(make_graphic("visuel_inconnu", SIZE))

    def test_comparison_card_only_for_nl_uk_tip(self):
        data = load_tips(DATA)
        japan = data.find("which-country-japan-kei-plate")
        self.assertIsNone(make_graphic("comparison_card", SIZE, japan))


class TestGraphicsIntegration(unittest.TestCase):
    """Les scènes graphiques se rendent sans placeholder, en 1080x1920."""

    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)

    def _render(self, tip_id: str) -> list[Path]:
        tip = self.data.find(tip_id)
        with tempfile.TemporaryDirectory() as tmp:
            frames = render_frames(tip, Path(tmp) / "out", Path(tmp) / "cache")
            paths = []
            for frame in frames:
                self.assertTrue(frame.path.is_file())
                with Image.open(frame.path) as image:
                    self.assertEqual(image.size, (WIDTH, HEIGHT))
                paths.append(frame.path)
            return paths

    def test_spain_portugal_frames(self):
        paths = self._render("two-countries-spain-portugal-street-signs")
        # Roulette animée + 4 indices (pop + frame posée) + tableau récap.
        roulette = [p for p in paths if "flag_roulette" in p.name]
        self.assertGreaterEqual(len(roulette), 24)
        self.assertEqual(len(paths), len(roulette) + 4 * 8 + 1)

    def test_regions_frames_without_cached_svg(self):
        # Sans cache : enseigne fictive + carte schématique de secours.
        paths = self._render("regions-france-phone-area-codes")
        self.assertEqual(len(paths), 4)  # 3 scènes + récap

    def test_yellow_plates_frames_with_comparison_card(self):
        paths = self._render("game-elements-yellow-plates-netherlands-uk")
        self.assertEqual(len(paths), 5)  # 4 scènes + récap


if __name__ == "__main__":
    unittest.main()
