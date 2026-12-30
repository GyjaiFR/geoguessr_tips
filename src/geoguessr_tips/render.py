"""Rendu des frames verticales 1080x1920 avec Pillow.

Une frame par scène, plus une frame récap/CTA. Priorité dans la zone image :
visuel graphique original forcé (``graphics.FORCED_GRAPHIC_VISUALS`` :
SALIDA/SAÍDA, enseigne fictive, carte annotée, comparaison de plaques),
sinon photo sourcée déjà dans le cache local (ou téléchargée explicitement
via ``download_images``), sinon visuel graphique de secours, sinon
placeholder indiquant le visuel attendu. Aucun téléchargement silencieux.
"""

from __future__ import annotations

import textwrap
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .graphics import FORCED_GRAPHIC_VISUALS, make_graphic
from .models import Scene, Tip

WIDTH, HEIGHT = 1080, 1920
MARGIN = 72

FORMAT_COLORS = {
    "which_country": (16, 42, 86),        # bleu nuit
    "two_countries_mixed": (92, 30, 62),  # prune
    "game_elements": (12, 74, 54),        # vert profond
    "regions": (110, 58, 14),             # ocre brûlé
}
FORMAT_LABELS = {
    "which_country": "WHICH COUNTRY?",
    "two_countries_mixed": "TWO COUNTRIES, ONE CLUE",
    "game_elements": "GEOGUESSR META",
    "regions": "REGIONS",
}

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
]
_FONT_REGULAR_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
] + _FONT_CANDIDATES


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    for candidate in _FONT_CANDIDATES if bold else _FONT_REGULAR_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()  # type: ignore[return-value]


@dataclass
class Frame:
    path: Path
    duration: float
    label: str


def scene_durations(tip: Tip) -> list[float]:
    """Répartit la durée cible entre scènes + récap, au prorata des mots."""
    weights = [max(4, len(scene.voiceover.split())) for scene in tip.scenes]
    weights.append(max(4, len(tip.recap.split()) + len(tip.cta.split())))
    total = sum(weights)
    return [tip.duration_seconds_target * w / total for w in weights]


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            trial = f"{current} {word}"
            if draw.textlength(trial, font=font) <= max_width:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _draw_wrapped(draw, text, font, x, y, max_width, fill, line_spacing=1.25):
    for line in _wrap(draw, text, font, max_width):
        draw.text((x, y), line, font=font, fill=fill)
        y += int(font.size * line_spacing)
    return y


def _cover_crop(image: Image.Image, width: int, height: int) -> Image.Image:
    image = image.convert("RGB")
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (max(width, round(image.width * scale)), max(height, round(image.height * scale)))
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def find_cached_image(tip: Tip, scene: Scene, cache_dir: Path) -> Path | None:
    """Cherche l'image d'une scène dans le cache local, sans réseau.

    Conventions : ``cache/<tip-id>/<visual>.{jpg,png,webp}`` ou le nom de
    fichier d'une image sourcée présent dans ``cache/<tip-id>/``.
    """
    tip_cache = cache_dir / tip.id
    if not tip_cache.is_dir():
        return None
    for suffix in (".jpg", ".jpeg", ".png", ".webp"):
        candidate = tip_cache / f"{scene.visual}{suffix}"
        if candidate.is_file():
            return candidate
    # Sinon, apparier la scène à une image sourcée téléchargée via des
    # mots-clés (le champ "need" est en français, "visual" en anglais).
    visual = scene.visual.lower()
    for visual_key, need_keys in _VISUAL_TO_NEED:
        if visual_key not in visual:
            continue
        for image in tip.sourced_images:
            filename = image.get("file")
            need = str(image.get("need") or "").lower()
            # Les SVG (fond de carte) ne sont pas des photos : ils sont
            # rasterisés par graphics.py, pas collés tels quels.
            if (filename and Path(filename).suffix.lower()
                    in (".jpg", ".jpeg", ".png", ".webp")
                    and any(k in need for k in need_keys)):
                candidate = tip_cache / filename
                if candidate.is_file():
                    return candidate
    return None


_VISUAL_TO_NEED = [
    ("netherlands", ["pays-bas"]),
    ("_uk", ["royaume-uni"]),
    ("kei", ["kei"]),
    ("license_plate", ["kei", "plaque jaune avant"]),
    ("location_360", ["rue japonaise", "alternative rue"]),
    ("calle", ["calle"]),
    ("rua", ["rua"]),
    ("france_map", ["carte de france"]),
    ("yellow_plate", ["plaque jaune avant"]),
]


def download_images(tip: Tip, cache_dir: Path) -> list[Path]:
    """Télécharge explicitement les images sourcées ayant une URL directe.

    À n'appeler que sur demande explicite de l'utilisateur (flag CLI).
    Les images restent dans le cache local, jamais dans le repo.
    """
    tip_cache = cache_dir / tip.id
    tip_cache.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    for image in tip.sourced_images:
        url = image.get("direct_url")
        filename = image.get("file")
        if not url or not filename:
            continue
        dest = tip_cache / filename
        if dest.is_file():
            downloaded.append(dest)
            continue
        request = urllib.request.Request(
            url, headers={"User-Agent": "geoguessr-tips/0.1 (image sourcing)"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            dest.write_bytes(response.read())
        downloaded.append(dest)
    return downloaded


def _placeholder(draw, box, visual: str, accent):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, radius=36, fill=(255, 255, 255), outline=accent, width=6)
    label = visual.replace("_", " ").upper()
    font = _font(44)
    wrapped = textwrap.wrap(label, width=24)
    total_h = len(wrapped) * 56
    y = y0 + (y1 - y0 - total_h) // 2 - 40
    small = _font(34, bold=False)
    draw.text(((x0 + x1) // 2, y), "VISUEL À INSÉRER", font=small,
              fill=(120, 120, 120), anchor="mm")
    y += 70
    for line in wrapped:
        draw.text(((x0 + x1) // 2, y), line, font=font, fill=(40, 40, 40), anchor="mm")
        y += 56


def _base_frame(tip: Tip, index_label: str) -> tuple[Image.Image, ImageDraw.ImageDraw, tuple]:
    bg = FORMAT_COLORS.get(tip.format, (30, 30, 30))
    accent = tuple(min(255, c + 90) for c in bg)
    image = Image.new("RGB", (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(image)
    # Bandeau format + progression
    draw.rectangle([0, 0, WIDTH, 150], fill=tuple(max(0, c - 14) for c in bg))
    draw.text((MARGIN, 48), FORMAT_LABELS.get(tip.format, tip.format.upper()),
              font=_font(52), fill=(255, 255, 255))
    draw.text((WIDTH - MARGIN, 58), index_label, font=_font(42),
              fill=(255, 255, 255), anchor="ra")
    title_size = 64 if len(tip.title) <= 42 else 54
    y = _draw_wrapped(draw, tip.title, _font(title_size), MARGIN, 200,
                      WIDTH - 2 * MARGIN, (255, 255, 255))
    return image, draw, accent


def render_scene_frame(tip: Tip, scene: Scene, index: int, total: int,
                       cache_dir: Path) -> Image.Image:
    image, draw, accent = _base_frame(tip, f"{index}/{total}")
    box = (MARGIN, 430, WIDTH - MARGIN, 1180)
    box_size = (box[2] - box[0], box[3] - box[1])
    graphic = None
    if scene.visual in FORCED_GRAPHIC_VISUALS:
        graphic = make_graphic(scene.visual, box_size, tip, cache_dir)
    cached = None if graphic is not None else find_cached_image(
        tip, scene, cache_dir)
    if graphic is not None:
        image.paste(graphic, (box[0], box[1]))
        draw.rounded_rectangle(box, radius=36, outline=accent, width=6)
    elif cached is not None:
        try:
            photo = _cover_crop(Image.open(cached), *box_size)
            image.paste(photo, (box[0], box[1]))
            draw.rounded_rectangle(box, radius=36, outline=accent, width=6)
        except Exception:
            _placeholder(draw, box, scene.visual, accent)
    else:
        fallback = make_graphic(scene.visual, box_size, tip, cache_dir)
        if fallback is not None:
            image.paste(fallback, (box[0], box[1]))
            draw.rounded_rectangle(box, radius=36, outline=accent, width=6)
        else:
            _placeholder(draw, box, scene.visual, accent)

    y = _draw_wrapped(draw, scene.voiceover, _font(58), MARGIN, 1260,
                      WIDTH - 2 * MARGIN, (255, 255, 255))
    if scene.subtitle_en:
        y += 24
        _draw_wrapped(draw, scene.subtitle_en, _font(44, bold=False), MARGIN, y,
                      WIDTH - 2 * MARGIN, (255, 226, 150))
    if scene.answer:
        draw.rounded_rectangle([MARGIN, HEIGHT - 210, MARGIN + 300, HEIGHT - 110],
                               radius=28, fill=(255, 255, 255))
        draw.text((MARGIN + 150, HEIGHT - 160), scene.answer, font=_font(56),
                  fill=(30, 30, 30), anchor="mm")
    return image


def render_recap_frame(tip: Tip, total: int) -> Image.Image:
    image, draw, accent = _base_frame(tip, f"{total}/{total}")
    draw.text((MARGIN, 470), "À RETENIR" if tip.language == "fr" else "REMEMBER",
              font=_font(52), fill=(255, 226, 150))
    y = _draw_wrapped(draw, tip.recap, _font(72), MARGIN, 580,
                      WIDTH - 2 * MARGIN, (255, 255, 255))
    if tip.recap_subtitle_en:
        y += 28
        y = _draw_wrapped(draw, tip.recap_subtitle_en, _font(46, bold=False),
                          MARGIN, y, WIDTH - 2 * MARGIN, (255, 226, 150))
    y += 90
    draw.rounded_rectangle([MARGIN, y, WIDTH - MARGIN, y + 260], radius=36,
                           fill=(255, 255, 255))
    _draw_wrapped(draw, tip.cta, _font(54), MARGIN + 48, y + 48,
                  WIDTH - 2 * MARGIN - 96, (30, 30, 30))
    return image


def render_frames(tip: Tip, out_dir: Path, cache_dir: Path) -> list[Frame]:
    """Écrit une frame PNG par scène + récap, retourne leurs durées."""
    out_dir.mkdir(parents=True, exist_ok=True)
    durations = scene_durations(tip)
    total = len(tip.scenes) + 1
    frames: list[Frame] = []
    for i, scene in enumerate(tip.scenes, 1):
        path = out_dir / f"frame_{i:02d}_{scene.visual}.png"
        render_scene_frame(tip, scene, i, total, cache_dir).save(path)
        frames.append(Frame(path=path, duration=durations[i - 1], label=scene.visual))
    recap_path = out_dir / f"frame_{total:02d}_recap.png"
    render_recap_frame(tip, total).save(recap_path)
    frames.append(Frame(path=recap_path, duration=durations[-1], label="recap"))
    return frames
