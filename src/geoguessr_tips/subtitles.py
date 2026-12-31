"""Sous-titres synchronisés : cues par segment parlé + export SRT.

Une cue par segment (scène, récap, CTA), calée sur la durée audio réelle en
mode voix, ou sur les durées estimées en mode --no-voice. Le fichier
principal est dans la langue du tip ; quand le format exige des sous-titres
anglais (regions), un second fichier ``.en.srt`` est exporté.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

from .models import Tip
from .render import display_text, scene_durations
from .tts import NarrationPlan, segment_specs

MAX_LINE_CHARS = 42


@dataclass
class Cue:
    start: float
    end: float
    text: str


def format_timestamp(seconds: float) -> str:
    total_ms = round(max(0.0, seconds) * 1000)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def cues_to_srt(cues: list[Cue]) -> str:
    blocks = []
    for i, cue in enumerate(cues, 1):
        # Sous-titre affiché : même typographie que l'écran
        # (espace avant « ? »), texte parlé inchangé.
        # Espace insécable : le « ? » ne passe jamais seul à la ligne.
        text = display_text(cue.text).replace(" ?", "\u00a0?")
        wrapped = "\n".join(
            textwrap.wrap(text, width=MAX_LINE_CHARS) or [text]
        )
        blocks.append(
            f"{i}\n{format_timestamp(cue.start)} --> "
            f"{format_timestamp(cue.end)}\n{wrapped}\n"
        )
    return "\n".join(blocks)


def _english_text(tip: Tip, text: str, subtitle_en: str | None) -> str:
    if subtitle_en:
        return subtitle_en
    return text  # tip déjà en anglais, ou traduction absente : texte source


def cues_from_plan(tip: Tip, plan: NarrationPlan) -> tuple[list[Cue], list[Cue] | None]:
    """Cues (langue du tip, anglais ou None) calées sur l'audio réel."""
    primary = [
        Cue(s.start, s.start + s.audio_duration, s.text) for s in plan.segments
    ]
    english = None
    if tip.subtitle_language == "en" and tip.language != "en":
        english = [
            Cue(s.start, s.start + s.audio_duration,
                _english_text(tip, s.text, s.subtitle_en))
            for s in plan.segments
        ]
    return primary, english


def cues_estimated(tip: Tip) -> tuple[list[Cue], list[Cue] | None]:
    """Cues du mode --no-voice, calées sur les durées estimées aux mots.

    Le récap et le CTA partagent la dernière frame : sa durée est répartie
    entre les deux cues au prorata des mots.
    """
    durations = scene_durations(tip)
    segments = segment_specs(tip)
    # La dernière frame estimée porte récap(s) + CTA : répartition au
    # prorata des mots entre ces segments de fin.
    tail = segments[len(tip.scenes):]
    weights = [max(4, len(seg.text.split())) for seg in tail]
    segment_durations = durations[:-1] + [
        durations[-1] * w / sum(weights) for w in weights]
    primary: list[Cue] = []
    english: list[Cue] = []
    start = 0.0
    for segment, duration in zip(segments, segment_durations):
        primary.append(Cue(start, start + duration, segment.text))
        english.append(Cue(
            start, start + duration,
            _english_text(tip, segment.text, segment.subtitle_en),
        ))
        start += duration
    if tip.subtitle_language == "en" and tip.language != "en":
        return primary, english
    return primary, None


def write_subtitles(
    tip: Tip,
    out_dir: Path,
    primary: list[Cue],
    english: list[Cue] | None,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / f"{tip.id}.srt"]
    paths[0].write_text(cues_to_srt(primary), encoding="utf-8")
    if english is not None:
        en_path = out_dir / f"{tip.id}.en.srt"
        en_path.write_text(cues_to_srt(english), encoding="utf-8")
        paths.append(en_path)
    return paths


def burned_subtitle_text(tip: Tip, text: str, subtitle_en: str | None) -> str:
    """Texte incrusté dans la frame : anglais si le format l'exige."""
    if tip.subtitle_language == "en" and tip.language != "en":
        return _english_text(tip, text, subtitle_en)
    return text
