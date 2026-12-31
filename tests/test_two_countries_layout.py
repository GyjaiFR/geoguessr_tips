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
    DIFFICULTY_STYLES,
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

    def test_difficulty_labels_data_validation_and_colors(self):
        # Étiquette couleur par tip (Jean-Guy, 2026-12-31) :
        # bleu beginner, vert easy, orange medium, rouge hard.
        # Recalibration Jean-Guy : salida/saída pas difficile à
        # retenir, easy vert comme calle/rua (pas medium orange).
        self.assertEqual([r.difficulty for r in self.tip.recap_table],
                         ["easy", "easy"])
        self.assertEqual(
            {k: v[1] for k, v in DIFFICULTY_STYLES.items()},
            {"beginner": (37, 99, 235), "easy": (22, 163, 74),
             "medium": (249, 115, 22), "hard": (220, 38, 38)})
        import copy
        bad = copy.deepcopy(self.data)
        for tip in bad.tips:
            if tip.recap_table:
                tip.recap_table[0].difficulty = "impossible"
        report = validate(bad)
        self.assertFalse(report.ok)
        self.assertTrue(any("difficulté" in e for e in report.errors))
        # Pastille visible dans l'en-tête quand le tip est donné :
        # verte sur les deux tips du pilote.
        with tempfile.TemporaryDirectory() as tmp:
            for visual, color in (("street_sign_calle", (22, 163, 74)),
                                  ("sign_salida", (22, 163, 74))):
                scene = [sc for sc in self.tip.scenes
                         if sc.visual == visual][0]
                img = render_scene_frame(
                    self.tip, scene, 2, 8, Path(tmp),
                    voiced=True).convert("RGB")
                header = [img.getpixel((x, y))
                          for x in range(0, 1080, 2)
                          for y in range(262, 345, 2)]
                self.assertIn(color, header, visual)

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

    def test_recap_category_labels_vertically_centered(self):
        # Retours Jean-Guy : libellé de catégorie et pastille de
        # difficulté centrés ensemble, en bloc, dans leur ligne et
        # sur le même axe horizontal (la pastille « easy » n'était
        # pas centrée avec le titre de la ligne, effet bizarre).
        th = self.data.find("two-countries-thailand-laos-plates")
        with tempfile.TemporaryDirectory() as tmp:
            img = render_recap_frame(
                th, 8, index=6, subtitle_text="Tip one",
                voiced=True, cache_dir=Path(tmp),
                recap_step=0).convert("RGB")
        # Lignes du tableau : y 694..964 et 978..1248 (row_h 270),
        # colonne catégorie x 48..348, texte foncé (30, 22, 8),
        # pastille easy verte (22, 163, 74).
        for row_y in (694, 978):
            # Zone intérieure : éviter les coins arrondis du tableau
            # (fond sombre visible) qui faussent la mesure.
            label = [(x, y) for y in range(row_y + 12, row_y + 258)
                     for x in range(80, 340)
                     if sum(img.getpixel((x, y))) < 150]
            badge = [(x, y) for y in range(row_y + 12, row_y + 258)
                     for x in range(80, 340)
                     if img.getpixel((x, y)) == (22, 163, 74)]
            self.assertTrue(label)
            self.assertTrue(badge)
            # Le bloc libellé + pastille est centré dans la ligne,
            # la pastille juste sous le libellé, même axe horizontal.
            block_center = (min(y for _, y in label)
                            + max(y for _, y in badge)) / 2
            self.assertAlmostEqual(block_center, row_y + 135, delta=16)
            self.assertLess(max(y for _, y in label),
                            min(y for _, y in badge))
            self.assertLess(min(y for _, y in badge)
                            - max(y for _, y in label), 48)
            label_cx = (min(x for x, _ in label)
                        + max(x for x, _ in label)) / 2
            badge_cx = (min(x for x, _ in badge)
                        + max(x for x, _ in badge)) / 2
            self.assertAlmostEqual(label_cx, badge_cx, delta=40)

    def test_recap_long_values_stay_in_their_cell(self):
        # Retour Jean-Guy 2026-12-31 (Pologne/Tchéquie) : « ulica ·
        # ł ę » sortait de sa cellule et collait « ulice · ř ů ».
        # Wrap + réduction de police : aucun pixel de texte foncé
        # dans la gouttière entre les deux colonnes pays.
        from PIL import ImageDraw
        from geoguessr_tips.render import _fit_cell_text
        img = Image.new("RGB", (1080, 400), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        for text in ("ulica · ł ę", "ulice · ř ů",
                     "a very long value indeed here"):
            font, lines, line_h = _fit_cell_text(draw, text, 306, 222)
            self.assertTrue(all(
                draw.textlength(line, font=font) <= 306
                for line in lines))
            self.assertLessEqual(len(lines) * line_h, 222)
        pl = self.data.find("two-countries-poland-czechia-street-signs")
        with tempfile.TemporaryDirectory() as tmp:
            frame = render_recap_frame(
                pl, 8, index=6, subtitle_text="Tip one", voiced=True,
                cache_dir=Path("cache"), recap_step=0).convert("RGB")
        # Colonnes pays : x 348..690 et 690..1032, ligne 1 y 694..964.
        # Aucun texte foncé à cheval sur la frontière x=690.
        for x in range(682, 699):
            for y in range(700, 958):
                self.assertGreater(sum(frame.getpixel((x, y))), 300,
                                   f"texte débordant en ({x},{y})")

    def test_recap_cells_reuse_tip_visuals_as_thumbnails(self):
        # Retour Jean-Guy 2026-12-31 : dans le tableau, revoir les
        # deux images déjà montrées pour chaque tip (ex. stops
        # Thaïlande/Laos), pas seulement le texte « 3 characters ».
        from geoguessr_tips.render import _recap_scene
        th = self.data.find("two-countries-thailand-laos-plates")
        self.assertEqual(
            [_recap_scene(th, cat, col).visual
             for cat in range(2) for col in range(2)],
            ["stop_sign_thailand", "stop_sign_laos",
             "license_plate_thailand", "license_plate_laos"])
        frame = render_recap_frame(
            th, 8, index=6, subtitle_text="Tip one", voiced=True,
            cache_dir=Path("cache"), recap_step=0).convert("RGB")
        # Cellules pays : x 348..690 / 690..1032, lignes y 694..964
        # et 978..1248. La zone vignette (haut de cellule) doit
        # contenir une vraie image : beaucoup de couleurs distinctes,
        # pas un fond uni jaune/blanc avec du texte.
        for row_y in (694, 978):
            for cell_x in (348, 690):
                colors = {
                    frame.getpixel((x, y))
                    for x in range(cell_x + 30, cell_x + 312, 3)
                    for y in range(row_y + 20, row_y + 190, 3)}
                self.assertGreater(len(colors), 40,
                                   (row_y, cell_x, len(colors)))

    def test_recap_variants_render(self):
        # 3 versions à comparer (Jean-Guy) : multiline / large /
        # inverted, toutes en 1080x1920 sans erreur.
        pl = self.data.find("two-countries-poland-czechia-street-signs")
        for variant in ("multiline", "large", "inverted"):
            frame = render_recap_frame(
                pl, 8, index=6, subtitle_text="Tip one", voiced=True,
                cache_dir=Path("cache"), recap_step=0,
                recap_variant=variant)
            self.assertEqual(frame.size, (1080, 1920))

    def test_continent_halo_date_and_format_title(self):
        # Accent par continent + épisode daté + titre du format
        # avec les pins (Jean-Guy, 2026-12-31).
        from geoguessr_tips.render import CONTINENT_HALOS, TWO_COUNTRIES_TITLE
        self.assertEqual(TWO_COUNTRIES_TITLE, "Tell Them Apart")
        # Hook d'ouverture standard (Jean-Guy, 2026-12-31) : la
        # formule du format est prononcée dès l'ouverture, nombre
        # d'indices adapté à l'épisode, sur les 3 pilotes.
        number_words = {1: "one clue", 2: "two clues", 3: "three clues"}
        for tip in self.data.tips:
            if not tip.recap_table:
                continue
            opening = tip.scenes[0].voiceover
            self.assertIn("Do you know how to tell them apart?",
                          opening, tip.id)
            self.assertIn(
                f"Today, {number_words[len(tip.recap_table)]} "
                "to help you find the geo meta.", opening, tip.id)
        self.assertEqual(set(CONTINENT_HALOS),
                         {"europe", "asia", "americas", "africa", "oceania"})
        pl = self.data.find("two-countries-poland-czechia-street-signs")
        th = self.data.find("two-countries-thailand-laos-plates")
        self.assertEqual((pl.continent, pl.publish_date),
                         ("europe", "2027-01-05"))
        self.assertEqual((th.continent, th.publish_date),
                         ("asia", "2027-01-09"))
        self.assertTrue(validate(self.data).ok)
        frames = {}
        for tip in (pl, th):
            frames[tip.id] = render_recap_frame(
                tip, 8, index=6, subtitle_text="Tip one", voiced=True,
                cache_dir=Path("cache"), recap_step=0).convert("RGB")
        # Liseré continent sous le bandeau (y=121) : violet Europe,
        # corail Asie.
        self.assertEqual(frames[pl.id].getpixel((540, 121)), (139, 92, 246))
        self.assertEqual(frames[th.id].getpixel((540, 121)), (255, 107, 87))
        # Halos différents entre continents (fond sous le tableau).
        self.assertNotEqual(frames[pl.id].getpixel((540, 1350)),
                            frames[th.id].getpixel((540, 1350)))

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

    def test_background_globe_lat_long_without_planisphere_points(self):
        # Fond retenu après retour Jean-Guy : globe latitudes /
        # longitudes discret, sans planisphère en points ni pins du bas.
        bg = _two_countries_background().convert("RGB")
        self.assertEqual(bg.size, (1080, 1920))
        # Traits turquoise atténués du globe lat/long.
        turquoise = sum(
            1 for x in range(0, 1080, 2) for y in range(430, 1480, 2)
            if bg.getpixel((x, y))[2] > bg.getpixel((x, y))[0] + 10)
        self.assertGreater(turquoise, 200)
        # Anciens pins bas gauche/droite retirés avec le planisphère.
        self.assertLess(bg.getpixel((122, 1677))[1], 80)
        self.assertLess(bg.getpixel((922, 1677))[0], 100)

    def test_pins_coral_violet_and_logo_watermark(self):
        from geoguessr_tips.render import (
            LOGO_WATERMARK_SIZE, LOGO_WATERMARK_Y, PIN_CORAL,
            PIN_VIOLET, WIDTH, _column_boxes, _draw_logo)
        self.assertEqual(PIN_VIOLET, (139, 92, 246))
        self.assertEqual(PIN_CORAL, (255, 107, 87))
        img = Image.new("RGB", (300, 200), (0, 0, 0))
        _draw_logo(img, 50, 20, size=80)
        colors = set(img.getdata())
        self.assertIn(PIN_VIOLET, colors)
        self.assertIn(PIN_CORAL, colors)
        # Pins du logo filigrane entiers dans la gouttière centrale
        # entre les colonnes : boîtes des pins dans l'avatar 640 px
        # (corail x 235..338, violet x 319..421), mises à l'échelle.
        left, right = _column_boxes()
        scale = LOGO_WATERMARK_SIZE / 640
        logo_x = (WIDTH - LOGO_WATERMARK_SIZE) // 2
        for pin_x0, pin_x1 in ((235, 338), (319, 421)):
            self.assertGreaterEqual(logo_x + pin_x0 * scale, left[2])
            self.assertLessEqual(logo_x + pin_x1 * scale, right[0])
        self.assertGreaterEqual(LOGO_WATERMARK_Y, left[1])
        # Fond par défaut = logo filigrane, différent du lat/long seul.
        self.assertNotEqual(
            list(_two_countries_background().getdata()),
            list(_two_countries_background("globe_lat_long").getdata()))

    def test_cta_two_paragraphs_space_before_question_mark(self):
        # Retours Jean-Guy 2026-12-31 : espace avant le « ? » de la
        # question de fin, et bloc de fin en deux paragraphes aérés
        # prenant la hauteur utile, pas un bloc compact illisible.
        from PIL import ImageDraw
        from geoguessr_tips.render import (
            MARGIN, WIDTH, _cta_layout, cta_paragraphs, display_text)
        self.assertEqual(display_text("apart? Tell"), "apart ? Tell")
        self.assertEqual(display_text("apart ? Tell"), "apart ? Tell")
        for tip in self.data.tips:
            if not tip.recap_table:
                continue
            paragraphs = cta_paragraphs(tip.cta)
            self.assertEqual(len(paragraphs), 2, tip.id)
            self.assertTrue(paragraphs[0].endswith("apart ?"), tip.id)
            self.assertTrue(paragraphs[1].startswith("Tell me"), tip.id)
            # Texte parlé inchangé dans les données.
            self.assertIn("apart? Tell", tip.cta, tip.id)
        # Noms de pays longs : tient dans la carte, sans débordement.
        draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
        box = (MARGIN, 500, WIDTH - MARGIN, 1700)
        for cta in (self.tip.cta,
                    "Know another way to tell Netherlands and Czechia "
                    "apart? Tell me in the comments, and follow for a "
                    "daily GeoGuessr tip."):
            paragraphs, blocks, gap, height = _cta_layout(draw, cta, box)
            self.assertEqual(len(paragraphs), 2)
            self.assertGreater(gap, 100)  # vraie respiration
            self.assertLessEqual(height, (box[3] - box[1]) - 120)
            self.assertGreaterEqual(blocks[0][0].size, 76)
            for font, lines, _ in blocks:
                for line in lines:
                    self.assertLessEqual(
                        draw.textlength(line, font=font),
                        (box[2] - box[0]) - 112, line)
                    self.assertNotEqual(line.strip(), "?")
        # Sous-titres affichés (SRT) : même espace, insécable.
        from geoguessr_tips.subtitles import Cue, cues_to_srt
        srt = cues_to_srt([Cue(0.0, 2.0, self.tip.cta)])
        self.assertIn("apart\u00a0?", srt)

    def test_column_chip_stays_inside_column(self):
        # Retour Jean-Guy 2026-12-31 : la bulle « short yellow »
        # sortait des bordures de sa colonne (460 px pour 432 px).
        # Géométrie contenue avec marges, pour les valeurs des
        # 3 pilotes et des valeurs longues synthétiques.
        from PIL import ImageDraw
        from geoguessr_tips.render import (
            CHIP_COLUMN_MARGIN, CHIP_TEXT_PADDING, _column_boxes,
            _column_chip_geometry)
        draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
        values = [value for tip in self.data.tips if tip.recap_table
                  for row in tip.recap_table for value in row.values]
        values += ["a very long value indeed here",
                   "anticonstitutionnellement"]
        self.assertIn("short yellow", values)
        for box in _column_boxes():
            for value in values:
                chip, font, lines, _ = _column_chip_geometry(
                    draw, value, box)
                self.assertGreaterEqual(
                    chip[0], box[0] + CHIP_COLUMN_MARGIN, (value, chip))
                self.assertLessEqual(
                    chip[2], box[2] - CHIP_COLUMN_MARGIN, (value, chip))
                self.assertGreaterEqual(chip[1], box[1], (value, chip))
                self.assertLessEqual(
                    chip[3], box[3] - CHIP_COLUMN_MARGIN, (value, chip))
                for line in lines:
                    self.assertLessEqual(
                        draw.textlength(line, font=font),
                        (chip[2] - chip[0]) - 2 * CHIP_TEXT_PADDING,
                        (value, line))
        # Pixel : plus aucun jaune de bulle hors de la colonne Laos
        # (x 624..1056) sur la frame concernée.
        th = self.data.find("two-countries-thailand-laos-plates")
        scene = [sc for sc in th.scenes
                 if sc.visual == "license_plate_laos"][0]
        frame = render_scene_frame(
            th, scene, 5, 8, Path("cache"),
            subtitle_text=scene.voiceover, voiced=True).convert("RGB")
        for x in list(range(1057, 1080)) + list(range(600, 624)):
            for y in range(1150, 1300):
                self.assertNotEqual(frame.getpixel((x, y)),
                                    (255, 205, 40), (x, y))

    def test_sticker_contains_whole_photo(self):
        # Photo paysage : contenue entière, jamais rognée en hauteur.
        source = Image.new("RGB", (960, 574), (200, 30, 30))
        sticker = _sticker(source, angle=0)
        self.assertLessEqual(sticker.width, 560)
        self.assertLess(sticker.height, sticker.width)


if __name__ == "__main__":
    unittest.main()
