"""Chargement et validation des données ``data/``.

Organisation (restructuration 2026-12-30, noms en anglais) : un
dossier par type de contenu — ``data/which-country/``,
``data/two-countries/``, ``data/meta/`` (thème 3 : formats
``game_elements`` et ``regions``) — un fichier JSON par vidéo, nommé
par son sujet, id stable dans le fichier. Ce qui est commun aux
formats mais propre à GeoGuessr vit dans ``data/common/``, en
sous-dossiers par nature (``catalog.json``, ``lexicon/``, ``flags/``,
``countries/``), réutilisé depuis un seul endroit, rien en double.
Le code moteur commun reste dans ``src/`` ; le transverse à tous les
projets vit dans le projet commun atelier-commun.

Les données sont la source de vérité éditoriale : chaque tip est
original, ses images sont sourcées avec une licence compatible avec un usage
commercial (ou remplacées par un visuel graphique original), et les sites de
référence ne servent qu'à apprendre/vérifier les faits.

Rétrocompatibilité : ``load_tips`` accepte aussi l'ancien fichier
unique ``tips.json`` (tous les tips dans une liste ``tips``).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

KNOWN_FORMATS = {
    "which_country",
    "two_countries_mixed",
    "game_elements",
    "regions",
}

# Dossier de données par type de contenu (data/<dossier>/*.json).
# Le thème 3 « meta » regroupe les formats game_elements et regions.
FORMAT_DIRECTORIES = {
    "which-country": {"which_country"},
    "two-countries": {"two_countries_mixed"},
    "meta": {"game_elements", "regions"},
}

# Formats 1 à 3 : en anglais. Format "regions" : langue du pays si possible,
# avec sous-titres anglais.
ENGLISH_FORMATS = KNOWN_FORMATS - {"regions"}

IMAGE_STATUSES = {"sourced", "sourced_with_original_graphics", "to_source"}

# Échelle de difficulté affichée en étiquette couleur à chaque tip
# du format deux pays (demande Jean-Guy, 2026-12-31) :
# beginner = bleu (très facile), easy = vert (facile),
# medium = orange (moyenne), hard = rouge (difficile/expert).
# Le champ vit sur chaque ligne recap_table, c'est-à-dire chaque
# catégorie d'indice donnée dans la vidéo.
DIFFICULTY_LEVELS = ("beginner", "easy", "medium", "hard")

REQUIRED_TIP_FIELDS = {
    "id",
    "format",
    "status",
    "language",
    "countries",
    "category",
    "title",
    "duration_seconds_target",
    "scenes",
    "recap",
    "cta",
    "images",
    "sources_consulted",
}


@dataclass
class Scene:
    timing: str
    visual: str
    voiceover: str
    subtitle_en: str | None = None
    answer: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class RecapRow:
    """Une catégorie d'indice du tableau récap (format deux pays).

    ``values`` : une valeur par pays, dans l'ordre de ``Tip.countries``
    (colonne gauche, colonne droite). ``voiceover`` : phrase parlée
    pendant que la ligne se remplit à l'écran.
    """

    category: str
    values: list[str]
    voiceover: str
    difficulty: str | None = None
    subtitle_en: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


# Accent variable par continent (Jean-Guy, 2026-12-31) : teinte de
# halo du format deux pays, effet de marque gardé.
CONTINENTS = {"europe", "asia", "americas", "africa", "oceania"}


@dataclass
class Tip:
    id: str
    format: str
    status: str
    language: str
    subtitle_language: str | None
    countries: list[str]
    category: str
    title: str
    duration_seconds_target: float
    scenes: list[Scene]
    recap: str
    cta: str
    images: dict[str, Any]
    sources_consulted: list[str]
    recap_table: list[RecapRow] = field(default_factory=list)
    # Continent de l'épisode (teinte de halo) et date de publication
    # prévue ISO (AAAA-MM-JJ), affichée discrètement avec le titre
    # du format pour rendre chaque épisode unique (Jean-Guy).
    continent: str | None = None
    publish_date: str | None = None
    recap_subtitle_en: str | None = None
    cta_subtitle_en: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    # Fichier source relatif au dossier data/ (ex.
    # "two-countries/spain-portugal-street-signs.json"), None en
    # chargement legacy tips.json.
    source_file: str | None = None

    @property
    def sourced_images(self) -> list[dict[str, Any]]:
        return list(self.images.get("sourced") or [])

    @property
    def graphics_alternatives(self) -> list[str]:
        return list(self.images.get("graphics_alternatives") or [])


@dataclass
class TipsData:
    version: int
    description: str
    formats: dict[str, str]
    tips: list[Tip]
    raw: dict[str, Any] = field(default_factory=dict)

    def find(self, tip_id: str) -> Tip:
        for tip in self.tips:
            if tip.id == tip_id:
                return tip
        known = ", ".join(t.id for t in self.tips)
        raise KeyError(f"Tip inconnu : {tip_id!r}. Tips connus : {known}")


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _scene_from_dict(raw: dict[str, Any]) -> Scene:
    return Scene(
        timing=str(raw.get("timing", "")),
        visual=str(raw.get("visual", "")),
        voiceover=str(raw.get("voiceover", "")),
        subtitle_en=raw.get("subtitle_en"),
        answer=raw.get("answer"),
        raw=raw,
    )


def _tip_from_dict(raw: dict[str, Any]) -> Tip:
    return Tip(
        id=str(raw.get("id", "")),
        format=str(raw.get("format", "")),
        status=str(raw.get("status", "")),
        language=str(raw.get("language", "")),
        subtitle_language=raw.get("subtitle_language"),
        countries=list(raw.get("countries") or []),
        category=str(raw.get("category", "")),
        title=str(raw.get("title", "")),
        duration_seconds_target=float(raw.get("duration_seconds_target") or 0),
        scenes=[_scene_from_dict(s) for s in raw.get("scenes") or []],
        recap=str(raw.get("recap", "")),
        cta=str(raw.get("cta", "")),
        images=dict(raw.get("images") or {}),
        sources_consulted=list(raw.get("sources_consulted") or []),
        recap_table=[
            RecapRow(
                category=str(row.get("category", "")),
                values=[str(v) for v in row.get("values") or []],
                voiceover=str(row.get("voiceover", "")),
                difficulty=(str(row["difficulty"]).strip().lower()
                            if row.get("difficulty") else None),
                subtitle_en=row.get("subtitle_en"),
                raw=row,
            )
            for row in raw.get("recap_table") or []
        ],
        continent=(str(raw["continent"]).strip().lower()
                   if raw.get("continent") else None),
        publish_date=(str(raw["publish_date"]).strip()
                      if raw.get("publish_date") else None),
        recap_subtitle_en=raw.get("recap_subtitle_en"),
        cta_subtitle_en=raw.get("cta_subtitle_en"),
        raw=raw,
    )


def load_tips(path: str | Path) -> TipsData:
    """Charge les tips (sans valider les règles métier).

    ``path`` = dossier ``data/`` (un sous-dossier par type de contenu,
    un JSON par vidéo, catalogue partagé dans ``common/catalog.json``)
    ou, en rétrocompatibilité, l'ancien fichier unique ``tips.json``.
    """
    path = Path(path)
    if path.is_dir():
        return _load_tips_directory(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    return TipsData(
        version=int(raw.get("version") or 0),
        description=str(raw.get("description", "")),
        formats=dict(raw.get("formats") or {}),
        tips=[_tip_from_dict(t) for t in raw.get("tips") or []],
        raw=raw,
    )


def _load_tips_directory(data_dir: Path) -> TipsData:
    catalog_path = data_dir / "common" / "catalog.json"
    catalog: dict[str, Any] = {}
    if catalog_path.is_file():
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    library = load_visual_library(data_dir)
    tips: list[Tip] = []
    for directory in FORMAT_DIRECTORIES:  # ordre des thèmes 1, 2, 3
        folder = data_dir / directory
        if not folder.is_dir():
            continue
        for file in sorted(folder.glob("*.json")):
            raw_tip = json.loads(file.read_text(encoding="utf-8"))
            _resolve_library_refs(raw_tip, library)
            tip = _tip_from_dict(raw_tip)
            tip.source_file = f"{directory}/{file.name}"
            tips.append(tip)
    return TipsData(
        version=int(catalog.get("version") or 0),
        description=str(catalog.get("description", "")),
        formats=dict(catalog.get("formats") or {}),
        tips=tips,
        raw=catalog,
    )


# Bibliothèque de visuels récurrents partagée (data/common/<catégorie>/,
# ex. street-signs/, bollards/, flags/, license-plates/) : mêmes
# catégories réutilisées avec des exemples différents selon les vidéos.
# Chaque visuel porte ses métadonnées licence/attribution/source et son
# statut de vérification avant publication ; les tips y font référence
# par {"library_ref": "<catégorie>/<id>", "need": ...} au lieu de
# dupliquer les métadonnées.
VISUAL_VERIFICATION_STATUSES = {"verified", "to_verify", "to_source"}


def load_visual_library(data_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Visuels de la bibliothèque partagée, indexés ``catégorie/id``."""
    common = Path(data_dir) / "common"
    library: dict[str, dict[str, Any]] = {}
    if not common.is_dir():
        return library
    for index_path in sorted(common.glob("*/index.json")):
        index = json.loads(index_path.read_text(encoding="utf-8"))
        category = str(index.get("category") or index_path.parent.name)
        for visual in index.get("visuals") or []:
            library[f"{category}/{visual.get('id', '')}"] = visual
    return library


def _resolve_library_refs(raw_tip: dict[str, Any],
                          library: dict[str, dict[str, Any]]) -> None:
    """Remplace les références bibliothèque par les métadonnées du visuel.

    Le ``need`` propre au tip est conservé ; une référence inconnue est
    laissée telle quelle pour que la validation la signale.
    """
    images = raw_tip.get("images") or {}
    resolved = []
    for image in images.get("sourced") or []:
        ref = image.get("library_ref")
        if ref and ref in library:
            merged = dict(library[ref])
            merged.update(image)
            resolved.append(merged)
        else:
            resolved.append(image)
    if "sourced" in images:
        images["sourced"] = resolved


def validate_visual_library(
        library: dict[str, dict[str, Any]]) -> ValidationReport:
    """Valide les métadonnées de chaque visuel de la bibliothèque."""
    report = ValidationReport()
    for ref, visual in sorted(library.items()):
        if not str(visual.get("id") or "").strip():
            report.errors.append(f"bibliothèque {ref} : id manquant")
        status = visual.get("verification_status")
        if status not in VISUAL_VERIFICATION_STATUSES:
            report.errors.append(
                f"bibliothèque {ref} : statut de vérification inconnu "
                f"{status!r} (attendu : "
                f"{sorted(VISUAL_VERIFICATION_STATUSES)})")
        if visual.get("kind") == "photo":
            for key in ("author", "licence", "attribution", "source_page"):
                if not str(visual.get(key) or "").strip():
                    report.errors.append(
                        f"bibliothèque {ref} : champ {key} manquant")
            licence = str(visual.get("licence") or "")
            if licence and not _licence_is_commercial(licence):
                report.errors.append(
                    f"bibliothèque {ref} : licence incompatible avec la "
                    f"monétisation : {licence!r}")
        if status == "to_verify" or visual.get("verify_before_publish"):
            report.warnings.append(
                f"bibliothèque {ref} : à reconfirmer avant publication"
                + (f" — {visual['verify_before_publish']}"
                   if visual.get("verify_before_publish") else ""))
    return report


def find_data_dir() -> Path | None:
    """Dossier ``data/`` du projet, ou None s'il est introuvable.

    Ordre : ``GEOGUESSR_TIPS_DATA``, ``./data``, racine du repo
    relative à ce fichier (``src/geoguessr_tips/`` -> ``../../data``).
    """
    candidates = []
    env = os.environ.get("GEOGUESSR_TIPS_DATA")
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(Path.cwd() / "data")
    candidates.append(Path(__file__).resolve().parents[2] / "data")
    for candidate in candidates:
        if (candidate / "common").is_dir():
            return candidate
    return None


def load_common_json(relative: str) -> dict[str, Any]:
    """JSON partagé de ``data/common/`` (ex. ``flags/flags.json``).

    Source unique des éléments communs aux formats (lexique, drapeaux,
    pays) : rien n'est dupliqué dans le code. Erreur explicite si le
    dossier de données est introuvable.
    """
    data_dir = find_data_dir()
    if data_dir is None:
        raise FileNotFoundError(
            "dossier data/ introuvable (GEOGUESSR_TIPS_DATA, ./data ou "
            "racine du repo) : impossible de charger "
            f"data/common/{relative}")
    path = data_dir / "common" / relative
    return json.loads(path.read_text(encoding="utf-8"))


def _licence_is_commercial(licence: str) -> bool:
    """Refuse les licences non commerciales / sans dérivés / inconnues."""
    text = licence.strip().lower()
    if not text or "à confirmer" in text and "cc by" not in text:
        return False
    if re.search(r"\bnc\b|-nc|non[ -]?commercial", text):
        return False
    if re.search(r"\bnd\b|-nd|no[ -]?deriv", text):
        return False
    return True


def validate(data: TipsData) -> ValidationReport:
    """Valide le schéma et les règles du projet. Ne modifie rien."""
    report = ValidationReport()

    if data.version < 1:
        report.errors.append("version des données absente ou invalide "
                             "(data/common/catalog.json)")
    unknown_formats = set(data.formats) - KNOWN_FORMATS
    if unknown_formats:
        report.errors.append(f"formats déclarés inconnus : {sorted(unknown_formats)}")
    if not data.tips:
        report.errors.append("aucun tip dans le fichier")

    seen_ids: set[str] = set()
    for tip in data.tips:
        prefix = tip.id or "<sans id>"
        missing = REQUIRED_TIP_FIELDS - set(tip.raw)
        if missing:
            report.errors.append(f"{prefix} : champs manquants {sorted(missing)}")
        if tip.id in seen_ids:
            report.errors.append(f"{prefix} : id en double")
        seen_ids.add(tip.id)

        if tip.format not in KNOWN_FORMATS:
            report.errors.append(f"{prefix} : format inconnu {tip.format!r}")
        if tip.source_file:
            directory = tip.source_file.split("/", 1)[0]
            allowed = FORMAT_DIRECTORIES.get(directory, set())
            if tip.format in KNOWN_FORMATS and tip.format not in allowed:
                report.errors.append(
                    f"{prefix} : format {tip.format!r} incohérent avec "
                    f"le dossier data/{directory}/ "
                    f"(attendu : {sorted(allowed)})"
                )
        if not tip.countries:
            report.errors.append(f"{prefix} : aucun pays")
        if tip.format == "two_countries_mixed":
            # Ouverture roulette drapeaux : exactement les deux pays du duel.
            if len(tip.countries) != 2:
                report.errors.append(
                    f"{prefix} : le format deux pays exige exactement "
                    f"2 pays (roulette), reçu {tip.countries}"
                )
            if tip.scenes and tip.scenes[0].visual != "flag_roulette":
                report.warnings.append(
                    f"{prefix} : l'ouverture du format deux pays devrait "
                    f"être la roulette drapeaux (visual flag_roulette), "
                    f"reçu {tip.scenes[0].visual!r}"
                )
        if tip.recap_table:
            if tip.format != "two_countries_mixed":
                report.errors.append(
                    f"{prefix} : recap_table réservé au format deux pays")
            if not 1 <= len(tip.recap_table) <= 3:
                report.errors.append(
                    f"{prefix} : recap_table doit avoir 1 à 3 catégories, "
                    f"reçu {len(tip.recap_table)}")
            for i, row in enumerate(tip.recap_table, 1):
                if not row.category.strip():
                    report.errors.append(
                        f"{prefix} recap_table {i} : catégorie vide")
                if len(row.values) != len(tip.countries) or not all(
                        v.strip() for v in row.values):
                    report.errors.append(
                        f"{prefix} recap_table {i} : une valeur par pays "
                        f"attendue ({len(tip.countries)}), reçu {row.values}")
                if not row.voiceover.strip():
                    report.errors.append(
                        f"{prefix} recap_table {i} : voix off vide")
                if row.difficulty not in DIFFICULTY_LEVELS:
                    report.errors.append(
                        f"{prefix} recap_table {i} : difficulté "
                        f"{row.difficulty!r} invalide, attendue parmi "
                        f"{list(DIFFICULTY_LEVELS)} (étiquette couleur)")
        if tip.continent is not None and tip.continent not in CONTINENTS:
            report.errors.append(
                f"{prefix} : continent {tip.continent!r} invalide, "
                f"attendu parmi {sorted(CONTINENTS)}")
        if tip.publish_date is not None:
            try:
                date.fromisoformat(tip.publish_date)
            except ValueError:
                report.errors.append(
                    f"{prefix} : publish_date {tip.publish_date!r} "
                    "invalide, format ISO AAAA-MM-JJ attendu")
        if tip.duration_seconds_target <= 0:
            report.errors.append(f"{prefix} : durée cible invalide")
        if not tip.scenes:
            report.errors.append(f"{prefix} : aucune scène")
        for i, scene in enumerate(tip.scenes, 1):
            if not scene.voiceover.strip():
                report.errors.append(f"{prefix} scène {i} : voix off vide")
            if not scene.visual.strip():
                report.errors.append(f"{prefix} scène {i} : visuel non décrit")

        # Règles de langue.
        if tip.format in ENGLISH_FORMATS and tip.language != "en":
            report.errors.append(
                f"{prefix} : le format {tip.format} doit être en anglais "
                f"(language={tip.language!r})"
            )
        if tip.format == "regions":
            if tip.subtitle_language != "en":
                report.errors.append(
                    f"{prefix} : le format regions exige des sous-titres anglais "
                    f"(subtitle_language={tip.subtitle_language!r})"
                )
            if tip.language != "en":
                for i, scene in enumerate(tip.scenes, 1):
                    if not (scene.subtitle_en or "").strip():
                        report.errors.append(
                            f"{prefix} scène {i} : sous-titre anglais manquant"
                        )
                if not (tip.recap_subtitle_en or "").strip():
                    report.warnings.append(
                        f"{prefix} : sous-titre anglais du récap manquant"
                    )

        # Images : sourcées avec licence commerciale, ou alternative graphique.
        status = tip.images.get("status")
        if status not in IMAGE_STATUSES:
            report.errors.append(f"{prefix} : statut images inconnu {status!r}")
        if status == "to_source":
            report.warnings.append(f"{prefix} : images encore à sourcer")
        if not tip.sourced_images and not tip.graphics_alternatives:
            report.errors.append(
                f"{prefix} : ni image sourcée ni alternative graphique"
            )
        for image in tip.sourced_images:
            label = image.get("file") or image.get("need") or "?"
            if image.get("library_ref") and not image.get("licence"):
                report.errors.append(
                    f"{prefix} image {label!r} : référence bibliothèque "
                    f"inconnue {image['library_ref']!r} "
                    f"(data/common/<catégorie>/index.json)"
                )
            for key in ("author", "licence", "source_page"):
                if not str(image.get(key) or "").strip():
                    report.errors.append(
                        f"{prefix} image {label!r} : champ {key} manquant"
                    )
            licence = str(image.get("licence") or "")
            if licence and not _licence_is_commercial(licence):
                report.errors.append(
                    f"{prefix} image {label!r} : licence incompatible avec "
                    f"la monétisation : {licence!r}"
                )
            if image.get("verify_before_publish"):
                report.warnings.append(
                    f"{prefix} image {label!r} : à reconfirmer avant "
                    f"publication — {image['verify_before_publish']}"
                )
        for alternative in tip.graphics_alternatives:
            # Les alternatives déjà implémentées dans graphics.py ne sont
            # plus un avertissement ; seules celles restant à générer le sont.
            if "implémenté" not in alternative.lower():
                report.warnings.append(
                    f"{prefix} : visuel graphique original à générer — "
                    f"{alternative}"
                )

    return report


FLAG_CREDIT = (
    'Flags: flag-icons by Panayiotis Lipiridis, MIT License '
    '(https://github.com/lipis/flag-icons), '
    'Copyright (c) 2013 Panayiotis Lipiridis.'
)


def build_description(tip: Tip, voice_credit: str | None = None,
                      music_credit: str | None = None,
                      flag_credit: str | None = None) -> str:
    """Texte de description à publier : crédits images/voix/musique + sources.

    Le format deux pays affiche les drapeaux officiels de la collection
    flag-icons (MIT, voir data/common/flags/) : son crédit est inclus
    par défaut, ``flag_credit`` permet de le remplacer.
    """
    lines = [tip.title, "", tip.recap, ""]
    credits = []
    for image in tip.sourced_images:
        attribution = str(image.get("attribution") or "").strip()
        if attribution:
            credits.append(f"- {attribution} ({image.get('source_page', '')})")
    if credits:
        lines.append("Images :")
        lines.extend(credits)
        lines.append("")
    if tip.graphics_alternatives:
        lines.append("Visuels graphiques originaux créés pour cette vidéo.")
        lines.append("")
    if flag_credit is None and tip.format == "two_countries_mixed":
        flag_credit = FLAG_CREDIT
    if flag_credit:
        lines.append(flag_credit)
        lines.append("")
    if voice_credit:
        lines.append(voice_credit)
        lines.append("")
    if music_credit:
        lines.append(music_credit)
        lines.append("")
    if tip.sources_consulted:
        lines.append("Sources consultées pour vérifier les faits :")
        lines.extend(f"- {url}" for url in tip.sources_consulted)
        lines.append("")
    lines.append(tip.cta)
    return "\n".join(lines).strip() + "\n"
