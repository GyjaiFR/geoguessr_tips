"""Chargement et validation de ``data/tips.json``.

Le fichier de données est la source de vérité éditoriale : chaque tip est
original, ses images sont sourcées avec une licence compatible avec un usage
commercial (ou remplacées par un visuel graphique original), et les sites de
référence ne servent qu'à apprendre/vérifier les faits.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KNOWN_FORMATS = {
    "which_country",
    "two_countries_mixed",
    "game_elements",
    "regions",
}

# Formats 1 à 3 : en anglais. Format "regions" : langue du pays si possible,
# avec sous-titres anglais.
ENGLISH_FORMATS = KNOWN_FORMATS - {"regions"}

IMAGE_STATUSES = {"sourced", "sourced_with_original_graphics", "to_source"}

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
    recap_subtitle_en: str | None = None
    cta_subtitle_en: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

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
        recap_subtitle_en=raw.get("recap_subtitle_en"),
        cta_subtitle_en=raw.get("cta_subtitle_en"),
        raw=raw,
    )


def load_tips(path: str | Path) -> TipsData:
    """Charge et parse le fichier de tips (sans valider les règles métier)."""
    path = Path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    return TipsData(
        version=int(raw.get("version") or 0),
        description=str(raw.get("description", "")),
        formats=dict(raw.get("formats") or {}),
        tips=[_tip_from_dict(t) for t in raw.get("tips") or []],
        raw=raw,
    )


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
        report.errors.append("version du fichier absente ou invalide")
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


def build_description(tip: Tip, voice_credit: str | None = None) -> str:
    """Texte de description à publier : crédits images/voix + sources."""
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
    if voice_credit:
        lines.append(voice_credit)
        lines.append("")
    if tip.sources_consulted:
        lines.append("Sources consultées pour vérifier les faits :")
        lines.extend(f"- {url}" for url in tip.sources_consulted)
        lines.append("")
    lines.append(tip.cta)
    return "\n".join(lines).strip() + "\n"
