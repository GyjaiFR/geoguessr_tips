"""Tests de la roulette drapeaux et du script Espagne/Portugal réécrit."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from geoguessr_tips.graphics import (
    _flag_image,
    _roulette_sequence,
    flag_roulette,
    make_graphic,
)
from geoguessr_tips.models import load_tips, validate
from geoguessr_tips.render import (
    ROULETTE_FPS,
    render_frames,
    render_scene_frame,
)

DATA = Path(__file__).resolve().parents[1] / "data"
SIZE = (936, 750)


def _different_pixels(a: Image.Image, b: Image.Image) -> int:
    return sum(1 for pa, pb in zip(a.convert("RGB").getdata(),
                                   b.convert("RGB").getdata()) if pa != pb)


class TestFlagRoulette(unittest.TestCase):
    def test_flags_are_distinct_and_sized(self):
        spain = _flag_image("ES", 320, 240)  # proportions flag-icons 4:3
        portugal = _flag_image("PT", 320, 240)
        self.assertEqual(spain.size, (320 * 2, 240 * 2))  # sur-échantillonné
        self.assertGreater(_different_pixels(spain, portugal), 5000)
        # Code inconnu : repli neutre, pas d'erreur.
        self.assertIsNotNone(_flag_image("XX", 320, 240))

    def test_roulette_animates_and_stops_on_the_pair(self):
        early = flag_roulette(SIZE, "ES", "PT", progress=0.15)
        mid = flag_roulette(SIZE, "ES", "PT", progress=0.55)
        final = flag_roulette(SIZE, "ES", "PT", progress=1.0)
        for image in (early, mid, final):
            self.assertEqual(image.size, SIZE)
        self.assertGreater(_different_pixels(early, mid), 5000)
        self.assertGreater(_different_pixels(mid, final), 5000)
        # Une autre paire donne une autre image finale (générique).
        other = flag_roulette(SIZE, "FR", "BE", progress=1.0)
        self.assertGreater(_different_pixels(final, other), 5000)

    def test_roulette_has_no_cage_or_border(self):
        # Juste les drapeaux qui défilent : les anciens emplacements du
        # cadre jaune, des repères et des ampoules restent au fond uni.
        image = flag_roulette(SIZE, "ES", "PT", progress=0.55).convert("RGBA")
        for point in [(36, 330), (428, 330), (508, 330), (900, 330),
                      (60, 44), (468, 44), (876, 44)]:
            self.assertEqual(image.getpixel(point)[3], 0, point)  # transparent

    def test_roulette_stops_with_three_flags_visible(self):
        # Précédent / choisi au centre / suivant, des deux côtés :
        # la séquence continue après la cible, et à l'arrêt les trois
        # emplacements (centres 106, 330, 554) portent un drapeau.
        for target, offset in (("ES", 0), ("PT", 7)):
            sequence = _roulette_sequence(target, offset)
            self.assertEqual(sequence[-2], target)
            self.assertNotEqual(sequence[-1], target)
            self.assertNotEqual(sequence[-3], target)
        image = flag_roulette(SIZE, "ES", "PT", progress=1.0).convert("RGBA")
        for center_x in (232, 704):
            for center_y in (106, 330, 554):
                self.assertGreater(
                    image.getpixel((center_x, center_y))[3], 0,
                    (center_x, center_y))

    def test_chosen_flag_highlighted_with_border_and_name_pill(self):
        # À l'arrêt, le drapeau central choisi est agrandi et bordé de
        # jaune, le nom en pastille collée à son bas ; les voisins sont
        # en retrait (estompés), sans ambiguïté de lecture.
        image = flag_roulette(SIZE, "ES", "PT", progress=1.0).convert("RGBA")
        # Bordure jaune sur le pourtour du drapeau central gauche
        # (centre 232,330, drapeau agrandi ~337x253).
        for point in [(232, 200), (232, 460), (60, 330), (404, 330)]:
            r, g, b, a = image.getpixel(point)
            self.assertGreater(a, 200, point)
            self.assertGreater(r, 200, point)
            self.assertGreater(g, 150, point)
            self.assertLess(b, 110, point)
        # Pastille nom jaune sous le drapeau central, pas sous le suivant.
        r, g, b, a = image.getpixel((150, 488))
        self.assertGreater(r, 200)
        self.assertGreater(g, 150)
        self.assertLess(b, 110)
        # Voisin du dessus estompé : alpha nettement sous l'opaque.
        self.assertLess(image.getpixel((232, 80))[3], 200)

    def test_dispatch_uses_tip_countries(self):
        data = load_tips(DATA)
        tip = data.find("two-countries-spain-portugal-street-signs")
        image = make_graphic("flag_roulette", SIZE, tip)
        self.assertIsNotNone(image)
        self.assertEqual(
            _different_pixels(image, flag_roulette(SIZE, "ES", "PT", 1.0)), 0)

    def test_render_expands_roulette_scene_preserving_duration(self):
        data = load_tips(DATA)
        tip = data.find("two-countries-spain-portugal-street-signs")
        with tempfile.TemporaryDirectory() as tmp:
            frames = render_frames(tip, Path(tmp) / "out", Path(tmp) / "cache")
            roulette = [f for f in frames if f.label == "flag_roulette"]
            self.assertGreaterEqual(len(roulette), 2 * ROULETTE_FPS)
            # Durée totale = cible (mode sans voix), roulette comprise,
            # à l'arrondi 1/30 s des sous-frames près.
            self.assertAlmostEqual(sum(f.duration for f in frames),
                                   tip.duration_seconds_target, delta=0.05)
            for frame in roulette:
                self.assertAlmostEqual(frame.duration * 30,
                                       round(frame.duration * 30), places=6)
            # Les sous-frames de roulette ouvrent la vidéo, dans l'ordre.
            self.assertEqual(frames[:len(roulette)], roulette)
            names = [f.path.name for f in roulette]
            self.assertEqual(names, sorted(names))

    def test_opening_stays_animated_after_flags_stop(self):
        # Retours Jean-Guy 2026-12-31 : entre l'arrêt des drapeaux
        # et le tip 1, l'image ne doit pas rester figée (titre TELL
        # THEM APART mot à mot, pins, bandeau TODAY · N CLUES,
        # segments) ; et ouverture nerveuse : 30 fps (aucune image
        # doublée à l'encodage), roulette calée en 1,6 s pendant
        # que la voix dit les deux pays, pas 2,6 s de rampe lente.
        from geoguessr_tips.render import ROULETTE_SPIN_SECONDS
        self.assertEqual(ROULETTE_FPS, 30)
        self.assertLessEqual(ROULETTE_SPIN_SECONDS, 1.7)
        data = load_tips(DATA)
        tip = data.find("two-countries-spain-portugal-street-signs")
        scene = tip.scenes[0]
        duration = 8.0  # durée du segment d'ouverture parlé resserré

        def frame_at(elapsed):
            return render_scene_frame(
                tip, scene, 1, 8, Path("cache"),
                subtitle_text=scene.voiceover, voiced=True,
                roulette_progress=1.0, opening_elapsed=elapsed,
                opening_duration=duration)

        stopped = frame_at(1.8)       # drapeaux arrêtés, titre en cours
        title = frame_at(3.6)         # TELL THEM APART révélé + pins
        banner = frame_at(5.6)        # bandeau TODAY · 2 CLUES
        segments = frame_at(7.6)      # segments presque remplis
        for earlier, later in ((stopped, title), (title, banner),
                               (banner, segments)):
            self.assertGreater(_different_pixels(earlier, later), 5000)
        # Le bandeau jaune est bien dans la zone libre sous les
        # drapeaux (centre ~1218) une fois apparu.
        r, g, b = banner.convert("RGB").getpixel((540, 1218))
        self.assertGreater(r, 200)
        self.assertGreater(g, 150)
        self.assertLess(b, 110)


class TestSpainPortugalScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)
        cls.tip = cls.data.find("two-countries-spain-portugal-street-signs")

    def test_opens_with_roulette_then_two_clues(self):
        visuals = [scene.visual for scene in self.tip.scenes]
        self.assertEqual(visuals, ["flag_roulette", "street_sign_calle",
                                   "street_sign_rua", "sign_salida",
                                   "sign_saida"])
        self.assertIn("two clues", self.tip.scenes[0].voiceover)

    def test_no_fake_guess_and_no_redundancy(self):
        spoken = " ".join(scene.voiceover for scene in self.tip.scenes)
        self.assertNotIn("three seconds", spoken.lower())
        self.assertNotIn("Spanish. Spain", spoken)
        self.assertNotIn("Portuguese. Portugal", spoken)
        self.assertNotIn("means exit in Spanish", spoken)

    def test_cta_asks_for_a_comment(self):
        self.assertIn("comments", self.tip.cta.lower())

    def test_validation_ok_and_two_countries_rule(self):
        report = validate(self.data)
        self.assertTrue(report.ok, report.errors)
        self.assertFalse(any("roulette" in w for w in report.warnings))


if __name__ == "__main__":
    unittest.main()
