"""Tests sur les 4 exemples réels de data/ (un dossier par type de contenu) + rendu de frames."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from geoguessr_tips.models import (
    build_description,
    load_tips,
    load_visual_library,
    validate,
    validate_visual_library,
)
from geoguessr_tips.render import HEIGHT, WIDTH, render_frames, scene_durations

DATA = Path(__file__).resolve().parents[1] / "data"


class TestRealExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_tips(DATA)

    def test_four_examples_one_per_format(self):
        self.assertEqual(len(self.data.tips), 6)
        self.assertEqual(
            {t.format for t in self.data.tips},
            {"which_country", "two_countries_mixed", "game_elements", "regions"},
        )

    def test_real_data_is_valid(self):
        report = validate(self.data)
        self.assertEqual(report.errors, [], msg="\n".join(report.errors))

    def test_data_layout_one_folder_per_content_type(self):
        # Un dossier par type de contenu, un fichier par vidéo nommé
        # par son sujet, ids stables, partagé dans data/common/.
        expected = {
            "which-country-japan-kei-plate":
                "which-country/japan-kei-plate.json",
            "two-countries-spain-portugal-street-signs":
                "two-countries/spain-portugal-street-signs.json",
            "game-elements-yellow-plates-netherlands-uk":
                "meta/yellow-plates-netherlands-uk.json",
            "regions-france-phone-area-codes":
                "meta/france-phone-area-codes.json",
            "two-countries-poland-czechia-street-signs":
                "two-countries/poland-czechia-street-signs.json",
            "two-countries-thailand-laos-plates":
                "two-countries/thailand-laos-plates.json",
        }
        self.assertEqual({t.id: t.source_file for t in self.data.tips},
                         expected)
        for relative in ("common/catalog.json",
                         "common/lexicon/pronunciation.json",
                         "common/flags/flags.json",
                         "common/countries/countries.json"):
            self.assertTrue((DATA / relative).is_file(), relative)
        self.assertFalse((DATA / "tips.json").exists())

    def test_folder_format_mismatch_is_rejected(self):
        broken = copy.deepcopy(self.data)
        broken.tips[0].source_file = "meta/japan-kei-plate.json"
        report = validate(broken)
        self.assertFalse(report.ok)

    def test_visual_library_categories_and_metadata(self):
        # Bibliothèque partagée par catégorie sous data/common/ :
        # chaque visuel porte licence/attribution/source et statut
        # de vérification ; les tips référencent, sans dupliquer.
        library = load_visual_library(DATA)
        categories = {ref.split("/")[0] for ref in library}
        self.assertTrue({"street-signs", "exit-signs", "flags", "license-plates",
                         "street-scenes", "maps"} <= categories)
        self.assertTrue((DATA / "common/bollards/index.json").is_file())
        report = validate_visual_library(library)
        self.assertEqual(report.errors, [], msg="\n".join(report.errors))
        for visual in library.values():
            self.assertIn(visual["verification_status"],
                          {"verified", "to_verify", "to_source"})
            if visual["kind"] == "photo":
                for key in ("author", "licence", "attribution",
                            "source_page"):
                    self.assertTrue(visual[key], (visual["id"], key))
        # Références résolues au chargement : attributions inchangées.
        tip = self.data.find("two-countries-spain-portugal-street-signs")
        self.assertTrue(all(img.get("licence")
                            for img in tip.sourced_images))
        self.assertIn("Sharon Hahn Darlin", build_description(tip))

    def test_legacy_tips_json_still_loads(self):
        import json
        legacy = {"version": 1, "description": "legacy",
                  "formats": {}, "tips": [self.data.tips[0].raw]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tips.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            loaded = load_tips(path)
        self.assertEqual([t.id for t in loaded.tips],
                         [self.data.tips[0].id])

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
