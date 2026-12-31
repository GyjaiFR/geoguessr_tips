"""Rendu des frames verticales 1080x1920 avec Pillow.

Une frame par scène, plus une frame récap/CTA. Priorité dans la zone image :
visuel graphique original forcé (``graphics.FORCED_GRAPHIC_VISUALS`` :
SALIDA/SAÍDA, enseigne fictive, carte annotée, comparaison de plaques),
sinon photo sourcée déjà dans le cache local (ou téléchargée explicitement
via ``download_images``), sinon visuel graphique de secours, sinon
placeholder indiquant le visuel attendu. Aucun téléchargement silencieux.

En mode voix (``voiced=True``), le gros texte de voix off disparaît : un
bandeau sous-titre synchronisé, sous la zone image, porte le texte de la
scène (en anglais pour le format regions) pendant sa durée audio. Le récap
et le CTA deviennent deux frames distinctes, chacune synchronisée sur son
segment parlé. Le mode sans voix garde la mise en page d'origine.

La scène ``flag_roulette`` (ouverture du format deux pays) est animée :
elle se déploie en sous-frames à ``ROULETTE_FPS`` images/seconde sur toute
sa durée (audio ou estimée), drapeaux défilant puis s'arrêtant sur les
deux pays du tip avec un « VS » central. Après l'arrêt, l'ouverture ne
reste pas figée pendant le hook parlé (~9 s, retour Jean-Guy
2026-12-31) : les pins corail/violet rebondissent, le titre
« TELL THEM APART » se révèle mot à mot sur « Do you know how to tell
them apart? », les drapeaux choisis pulsent, puis un bandeau
« TODAY · N CLUES » apparaît sur « Today, two clues… » avec les
segments des tips qui se remplissent jusqu'au premier indice.

Format deux pays (``recap_table`` présent) : fond propre au format
(logo final The Geo Meta en filigrane sur globe latitudes/longitudes discret, deux pins corail/violet côte à côte en haut), haut en
« drapeau + nom VS nom + drapeau », progression des tips visible
(Tip n/N + segments), étiquette couleur de difficulté à chaque tip
(bleu beginner / vert easy / orange medium / rouge hard, champ
``difficulty`` de la ligne recap_table), mise en page deux colonnes occupant la hauteur
utile — colonne gauche pays 1, colonne droite pays 2, en-tête de
catégorie, drapeaux officiels en tête de colonne, photos agrandies. Chaque indice
est un cliché/sticker incliné (vraie photo du cache si disponible, sinon
carte graphique) qui apparaît en mini-animation pop/flash quand il est
annoncé ; l'autre côté reste visible une fois révélé. La conclusion est
un tableau récapitulatif (une ligne par catégorie, une colonne par pays)
affiché en entier dès le départ, avec surlignage de la ligne dont la
voix parle (pas de remplissage progressif ni de points d'attente).
Chaque cellule réutilise en vignette le visuel déjà montré pour le
tip, avec le texte court en complément (Jean-Guy, 2026-12-31).
"""

from __future__ import annotations

import base64
import io
import math
import textwrap
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .graphics import (FORCED_GRAPHIC_VISUALS, country_name,
                       flag_image, make_graphic)
from .models import Scene, Tip

WIDTH, HEIGHT = 1080, 1920
MARGIN = 72

FORMAT_COLORS = {
    "which_country": (16, 42, 86),        # bleu nuit
    "two_countries_mixed": (92, 30, 62),  # prune
    "game_elements": (12, 74, 54),        # vert profond
    "regions": (110, 58, 14),             # ocre brûlé
}
# Titre du format deux pays affiché en haut avec les deux pins :
# « Tell Them Apart », choisi par Jean-Guy le 2026-12-31 (pas
# « Spot the Difference ») — la formule est déjà prononcée dans
# l'ouverture, bon pour l'effet de marque.
TWO_COUNTRIES_TITLE = "Tell Them Apart"

# Teinte de halo par continent (accent variable validé par Jean-Guy,
# 2026-12-31 : petit changement, effet de marque gardé). (couleur,
# alpha max du halo) — Asie corail renforcé, Amériques turquoise discret.
CONTINENT_HALOS = {
    "europe": ((139, 92, 246), 64),    # violet
    "asia": ((255, 107, 87), 88),      # corail renforcé
    "americas": ((45, 212, 191), 44),  # turquoise discret
    "africa": ((249, 115, 22), 64),    # orange
    "oceania": ((59, 130, 246), 64),   # bleu
}

FORMAT_LABELS = {
    "which_country": "WHICH COUNTRY?",
    "two_countries_mixed": "TELL THEM APART",
    "game_elements": "GEOGUESSR META",
    "regions": "REGIONS",
}

# Roulette drapeaux : cadence des sous-frames d'animation de la scène
# d'ouverture (l'assemblage ffmpeg reste à 30 fps ; les durées des
# sous-frames sont alignées sur la grille 1/30 s pour ne rien perdre à
# l'assemblage). Le défilement dure ~2,6 s ; ensuite l'animation
# d'ouverture (titre, pins, bandeau clues) prend le relais jusqu'à la
# fin du segment parlé, sans écran figé (retour Jean-Guy 2026-12-31 :
# ~7 s d'image immobile entre l'arrêt des drapeaux et le tip 1).
ROULETTE_FPS = 15
ROULETTE_SPIN_SECONDS = 2.6
ROULETTE_VISUAL = "flag_roulette"

# Étiquette de difficulté par tip (Jean-Guy, 2026-12-31) : une
# petite pastille couleur dans l'en-tête de catégorie quand le tip
# est donné, rappelée dans le tableau récap. Libellé en anglais
# (vidéos en anglais), texte blanc sauf sur l'orange où le noir
# reste plus lisible.
DIFFICULTY_STYLES = {
    "beginner": ("BEGINNER", (37, 99, 235), (255, 255, 255)),   # bleu
    "easy": ("EASY", (22, 163, 74), (255, 255, 255)),           # vert
    "medium": ("MEDIUM", (249, 115, 22), (30, 22, 8)),          # orange
    "hard": ("HARD", (220, 38, 38), (255, 255, 255)),           # rouge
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


def _fit_cell_text(draw, text: str, max_width: int, max_height: int,
                   start_size: int = 68, min_size: int = 30):
    """Texte tenant dans une cellule : retour à la ligne + police réduite.

    Essaie de la plus grande à la plus petite police ; à chaque taille,
    le texte est wrappé sur ``max_width`` et doit tenir en hauteur.
    Un mot unique plus large que la cellule force la réduction, puis
    en dernier recours la coupure du mot. Générique : aucun texte de
    cellule ne doit déborder sur la colonne voisine (retour Jean-Guy
    2026-12-31, récap Pologne/Tchéquie « ulica · ł ę » collé à
    « ulice · ř ů »).
    Retourne (font, lignes, hauteur de ligne).
    """
    multi = None
    for size in range(start_size, min_size - 1, -2):
        font = _font(size)
        lines = _wrap(draw, text, font, max_width)
        line_h = int(size * 1.22)
        if (len(lines) * line_h <= max_height
                and all(draw.textlength(line, font=font) <= max_width
                        for line in lines)):
            if len(lines) == 1:
                return font, lines, line_h
            if multi is None:
                multi = (font, lines, line_h)
            # Une ligne en police encore lisible vaut mieux que deux
            # lignes avec un mot/une lettre orpheline (« ę » seul).
            if size <= 46:
                return multi
    if multi is not None:
        return multi
    font = _font(min_size)
    lines: list[str] = []
    for line in _wrap(draw, text, font, max_width):
        while draw.textlength(line, font=font) > max_width and len(line) > 1:
            cut = len(line) - 1
            while cut > 1 and draw.textlength(line[:cut], font=font) > max_width:
                cut -= 1
            lines.append(line[:cut])
            line = line[cut:]
        lines.append(line)
    return font, lines, int(min_size * 1.22)


def _draw_cell_text(draw, text: str, cx: int, cy: int, max_width: int,
                    max_height: int, fill, start_size: int = 68,
                    min_size: int = 30):
    """Texte centré dans sa cellule, jamais débordant (voir _fit_cell_text)."""
    font, lines, line_h = _fit_cell_text(
        draw, text, max_width, max_height, start_size, min_size)
    first_cy = cy - (len(lines) - 1) * line_h // 2
    for j, line in enumerate(lines):
        draw.text((cx, first_cy + j * line_h), line, font=font,
                  fill=fill, anchor="mm")
    return font, lines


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


BACKGROUND_VARIANTS = ("logo_watermark", "globe_lat_long", "gradient_pins", "clean_logo")
DEFAULT_BACKGROUND = "logo_watermark"
PIN_CORAL = (255, 107, 87)
PIN_VIOLET = (139, 92, 246)
# Filigrane centré dans la gouttière entre les deux colonnes
# (456..624) : à 520 px, les pins du logo (corail x≈471..555,
# violet x≈539..622) restent entiers et visibles, sans être
# masqués par les panneaux ni les stickers (retour Jean-Guy
# 2026-12-30, frame 15 s).
LOGO_WATERMARK_SIZE = 520
LOGO_WATERMARK_Y = 520
LOGO_WATERMARK_ALPHA = 112
COLUMN_PANEL_ALPHA = 104
LOGO_AVATAR_PATH = (Path(__file__).resolve().parents[2]
                    / "data" / "common" / "branding"
                    / "the-geo-meta-avatar.png")


def _is_two_countries(tip: Tip) -> bool:
    return tip.format == "two_countries_mixed" and bool(tip.recap_table)


def _draw_pin(draw, cx: float, cy: float, size: float, color,
              hole=(255, 255, 255, 255)) -> None:
    """Pin de carte stylisé : tête ronde + pointe, trou central."""
    r = size / 2
    draw.polygon([(cx - r * 0.72, cy + r * 0.55),
                  (cx + r * 0.72, cy + r * 0.55),
                  (cx, cy + size * 0.95)], fill=color)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
    hr = r * 0.42
    draw.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=hole)


def _draw_logo(image: Image.Image, x: int, y: int, size: int = 72,
               alpha: int = 255) -> None:
    """Deux pins côte à côte, corail / violet (duo acté par Jean-Guy)."""
    overlay = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    _draw_pin(draw, size * 0.62, size * 0.72, size * 0.92,
              PIN_CORAL + (alpha,))
    _draw_pin(draw, size * 1.38, size * 0.72, size * 0.92,
              PIN_VIOLET + (alpha,))
    image.paste(overlay, (x, y), overlay)


def _draw_globe_lat_long(draw) -> None:
    """Globe latitudes/longitudes discret en filigrane.

    Retour Jean-Guy 2026-12-30 : retirer le planisphère en points,
    garder seulement un globe avec méridiens et parallèles. Le logo
    final prendra cette place en fond une fois le globe du logo
    décidé ; en attendant, aucun continent ni pointillé.
    Projection orthographique légèrement inclinée, dessinée en code.
    """
    cx, cy, radius = WIDTH // 2, 950, 520
    tilt = math.radians(18)

    def project(lat_deg: float, lon_deg: float):
        lat, lon = math.radians(lat_deg), math.radians(lon_deg)
        x = cx + radius * math.cos(lat) * math.sin(lon)
        y = cy - radius * (math.sin(lat) * math.cos(tilt)
                           - math.cos(lat) * math.cos(lon)
                           * math.sin(tilt))
        return x, y

    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                 outline=(64, 196, 190, 52), width=3)
    # Méridiens (longitudes), face visible du globe.
    for lon in range(-75, 76, 15):
        points = [project(lat, lon) for lat in range(-90, 91, 3)]
        alpha = 52 if lon == 0 else 38
        draw.line(points, fill=(64, 196, 190, alpha), width=3)
    # Parallèles (latitudes), face visible du globe.
    for lat in range(-75, 76, 15):
        points = [project(lat, lon) for lon in range(-90, 91, 3)]
        alpha = 52 if lat == 0 else 38
        draw.line(points, fill=(64, 196, 190, alpha), width=3)


def _paste_logo_watermark(image: Image.Image,
                          alpha: int = LOGO_WATERMARK_ALPHA) -> None:
    """Logo final The Geo Meta (globe + pins corail/violet) en filigrane."""
    if LOGO_AVATAR_PATH.exists():
        logo = Image.open(LOGO_AVATAR_PATH).convert("RGBA")
    else:
        # Asset versionné en base64 texte (push GitHub UTF-8 uniquement).
        b64 = LOGO_AVATAR_PATH.with_suffix(".png.b64")
        if not b64.exists():
            return
        logo = Image.open(io.BytesIO(
            base64.b64decode(b64.read_text()))).convert("RGBA")
    logo = logo.resize((LOGO_WATERMARK_SIZE, LOGO_WATERMARK_SIZE),
                       Image.LANCZOS)
    # Masque circulaire large : pas de carré visible, mais le pin du
    # haut (vers Stockholm, qui dépasse du globe) ne doit pas être
    # rogné. Le logo est dimensionné/positionné pour que ses deux
    # pins tombent dans la gouttière centrale entre les colonnes.
    mask = Image.new("L", logo.size, 0)
    ImageDraw.Draw(mask).ellipse(
        [6, 6, LOGO_WATERMARK_SIZE - 6, LOGO_WATERMARK_SIZE - 6],
        fill=255)
    a = mask.point(lambda v: v * alpha // 255)
    logo.putalpha(a)
    image.paste(logo, ((WIDTH - LOGO_WATERMARK_SIZE) // 2,
                       LOGO_WATERMARK_Y), logo)


def _continent_halo(image: Image.Image, continent: str | None) -> None:
    """Halo radial teinté par continent, discret derrière le contenu."""
    spec = CONTINENT_HALOS.get(continent or "")
    if spec is None:
        return
    color, alpha_max = spec
    cx, cy, radius = WIDTH // 2, 820, 620
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    steps = 28
    for i in range(steps, 0, -1):
        r = radius * i / steps
        alpha = int(alpha_max * (1 - i / steps) ** 1.6)
        if alpha <= 0:
            continue
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     fill=color + (alpha,))
    image.paste(overlay, (0, 0), overlay)


def _two_countries_background(variant: str = DEFAULT_BACKGROUND,
                              continent: str | None = None) -> Image.Image:
    """Fond propre au format deux pays, discret sous le contenu.

    Variante retenue ``logo_watermark`` : logo final The Geo Meta en
    filigrane sur globe latitudes/longitudes discret (choix Jean-Guy
    2026-12-30, pins corail/violet). Autres variantes conservées pour
    maquettes : ``globe_lat_long``, ``gradient_pins``, ``clean_logo``.
    """
    if variant == "gradient_pins":
        top, bottom = (96, 32, 66), (18, 38, 84)
        image = Image.new("RGB", (WIDTH, HEIGHT), top)
        draw = ImageDraw.Draw(image)
        for y in range(HEIGHT):
            t = y / HEIGHT
            draw.line([(0, y), (WIDTH, y)],
                      fill=tuple(round(top[i] + (bottom[i] - top[i]) * t)
                                 for i in range(3)))
    elif variant == "clean_logo":
        image = Image.new("RGB", (WIDTH, HEIGHT), (64, 22, 54))
        _draw_logo(image, WIDTH // 2 - 260, 1320, size=260, alpha=34)
        draw = ImageDraw.Draw(image)
        draw.polygon([(0, HEIGHT), (WIDTH, HEIGHT - 260), (WIDTH, HEIGHT)],
                     fill=(74, 28, 62))
        return image
    else:  # logo_watermark (retenue) ou globe_lat_long : lat/long discret
        top, bottom = (76, 26, 60), (30, 24, 66)  # prune → bleu nuit
        image = Image.new("RGB", (WIDTH, HEIGHT), top)
        draw = ImageDraw.Draw(image)
        for y in range(HEIGHT):
            t = y / HEIGHT
            draw.line([(0, y), (WIDTH, y)],
                      fill=tuple(round(top[i] + (bottom[i] - top[i]) * t)
                                 for i in range(3)))
        _continent_halo(image, continent)
        overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        _draw_globe_lat_long(ImageDraw.Draw(overlay))
        image.paste(overlay, (0, 0), overlay)
        if variant == "logo_watermark":
            _paste_logo_watermark(image)
        return image
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for cx, cy, r in ((120, 1620, 280), (980, 360, 300)):
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     outline=(255, 255, 255, 28), width=3)
    image.paste(overlay, (0, 0), overlay)
    return image


def _draw_matchup_header(image, tip: Tip, cache_dir: Path | None) -> None:
    """Haut two-countries : drapeau + nom VS nom + drapeau."""
    draw = ImageDraw.Draw(image)
    y = 142
    for side in range(2):
        code = tip.countries[side]
        name = country_name(code).upper()
        size = 54
        while size > 30 and draw.textlength(name, font=_font(size)) > 238:
            size -= 4
        font = _font(size)
        flag = flag_image(code, 128, 96, cache_dir)
        if side == 0:
            image.paste(flag, (56, y), flag)
            draw = ImageDraw.Draw(image)
            draw.text((204, y + 48), name, font=font,
                      fill=(255, 255, 255), anchor="lm")
        else:
            image.paste(flag, (WIDTH - 56 - 128, y), flag)
            draw = ImageDraw.Draw(image)
            draw.text((WIDTH - 204, y + 48), name, font=font,
                      fill=(255, 255, 255), anchor="rm")
    draw.ellipse([WIDTH // 2 - 44, y + 4, WIDTH // 2 + 44, y + 92],
                 fill=(255, 205, 40))
    draw.text((WIDTH // 2, y + 50), "VS", font=_font(42),
              fill=(30, 22, 8), anchor="mm")


def _draw_tip_progress(draw, tip: Tip, current: int, y: int = 404) -> None:
    """Timeline des tips : « TIP n/N » + un segment par catégorie."""
    total = len(tip.recap_table)
    if not total:
        return
    label = f"TIP {current + 1}/{total}" if current >= 0 else f"{total} TIPS"
    draw.text((56, y), label, font=_font(38),
              fill=(255, 226, 150), anchor="lm")
    x0, x1 = 300, WIDTH - 56
    gap = 14
    seg_w = (x1 - x0 - gap * (total - 1)) / total
    for i in range(total):
        x = x0 + i * (seg_w + gap)
        fill = (255, 205, 40) if i <= current else (255, 255, 255)
        if i > current:
            fill = (150, 120, 140)
        draw.rounded_rectangle([x, y - 11, x + seg_w, y + 11], radius=11,
                               fill=fill)


def _draw_footer(image, tip: Tip) -> None:
    """Signature de chaîne en bas, pour ne pas laisser de zone vide."""
    if not _is_two_countries(tip):
        return
    _draw_logo(image, WIDTH // 2 - 185, 1762, size=52, alpha=235)
    draw = ImageDraw.Draw(image)
    draw.text((WIDTH // 2 - 69, 1808), "THE GEO META",
              font=_font(36), fill=(255, 226, 150), anchor="lm")


def _base_frame(tip: Tip, index_label: str,
                background_variant: str = DEFAULT_BACKGROUND,
                show_matchup: bool = True,
                cache_dir: Path | None = None
                ) -> tuple[Image.Image, ImageDraw.ImageDraw, tuple]:
    bg = FORMAT_COLORS.get(tip.format, (30, 30, 30))
    accent = tuple(min(255, c + 90) for c in bg)
    if _is_two_countries(tip):
        image = _two_countries_background(background_variant,
                                          continent=tip.continent)
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, WIDTH, 118], fill=(52, 18, 44))
        halo = CONTINENT_HALOS.get(tip.continent or "")
        if halo is not None:
            draw.rectangle([0, 118, WIDTH, 124], fill=halo[0])
        # En haut : les deux pins corail/violet côte à côte (les deux
        # pays à différencier, à garder — Jean-Guy) + petit titre du
        # format, groupe centré sans encombrer ; logo en filigrane.
        title = TWO_COUNTRIES_TITLE.upper()
        title_font = _font(40)
        title_w = draw.textlength(title, font=title_font)
        group_w = 104 + 18 + title_w
        # Légèrement décentré à gauche pour laisser la date à droite.
        group_x = int(500 - group_w // 2)
        _draw_logo(image, group_x, 12, size=48)
        draw = ImageDraw.Draw(image)
        draw.text((group_x + 122, 60), title, font=title_font,
                  fill=(255, 226, 150), anchor="lm")
        # Date de l'épisode, discrète à droite du titre : chaque
        # épisode est daté et unique (« le two countries du … »).
        if tip.publish_date:
            try:
                from datetime import date as _date
                label = _date.fromisoformat(
                    tip.publish_date).strftime("%b %-d, %Y")
            except ValueError:
                label = tip.publish_date
            draw.text((WIDTH - 44, 60), label, font=_font(30, bold=False),
                      fill=(216, 196, 214), anchor="rm")
        if show_matchup and len(tip.countries) >= 2:
            _draw_matchup_header(image, tip, cache_dir)
            draw = ImageDraw.Draw(image)
        return image, draw, accent
    image = Image.new("RGB", (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(image)
    # Bandeau format + progression
    draw.rectangle([0, 0, WIDTH, 150], fill=tuple(max(0, c - 14) for c in bg))
    draw.text((MARGIN, 48), FORMAT_LABELS.get(tip.format, tip.format.upper()),
              font=_font(52), fill=(255, 255, 255))
    draw.text((WIDTH - MARGIN, 58), index_label, font=_font(42),
              fill=(255, 255, 255), anchor="ra")
    title_size = 64 if len(tip.title) <= 42 else 54
    _draw_wrapped(draw, tip.title, _font(title_size), MARGIN, 200,
                  WIDTH - 2 * MARGIN, (255, 255, 255))
    return image, draw, accent


def _draw_subtitle_band(draw, text: str, accent, top: int = 1300) -> int:
    """Bandeau sous-titre lisible en vertical, sous la zone image."""
    font = _font(48)
    max_width = WIDTH - 2 * MARGIN - 64
    lines = _wrap(draw, text, font, max_width)
    line_h = int(font.size * 1.3)
    height = len(lines) * line_h + 56
    box = (MARGIN - 24, top, WIDTH - MARGIN + 24, top + height)
    draw.rounded_rectangle(box, radius=32, fill=(16, 16, 16),
                           outline=accent, width=4)
    y = top + 28
    for line in lines:
        draw.text((WIDTH // 2, y), line, font=font, fill=(255, 255, 255),
                  anchor="ma")
        y += line_h
    return top + height


# ---------------------------------------------------------------------------
# Format deux pays : deux colonnes, stickers photo, tableau récap
# ---------------------------------------------------------------------------

POP_SECONDS = 0.45
POP_FPS = 15


def _two_countries_layout(tip: Tip) -> bool:
    return tip.format == "two_countries_mixed" and bool(tip.recap_table)


def _clue_position(tip: Tip, scene: Scene) -> tuple[int, int] | None:
    """(catégorie, côté) d'une scène d'indice, ou None hors format.

    Les scènes d'indices vont par paires après l'ouverture : catégorie 1
    gauche/droite, catégorie 2 gauche/droite, etc. (1 à 3 catégories).
    """
    if not _two_countries_layout(tip) or scene.visual == ROULETTE_VISUAL:
        return None
    clue_scenes = [sc for sc in tip.scenes if sc.visual != ROULETTE_VISUAL]
    if scene not in clue_scenes:
        return None
    index = clue_scenes.index(scene)
    category, side = divmod(index, 2)
    if category >= len(tip.recap_table):
        return None
    return category, side


def _column_boxes() -> list[tuple[int, int, int, int]]:
    # Colonnes hautes occupant la hauteur utile, séparées par une
    # gouttière centrale de 168 px où le logo filigrane et ses deux
    # pins restent entiers et visibles (retours Jean-Guy).
    return [(24, 440, 456, 1345), (624, 440, WIDTH - 24, 1345)]


def _difficulty_badge(draw, difficulty: str | None, cx: float,
                      cy: float, font_size: int = 30) -> float:
    """Pastille couleur de difficulté centrée en (cx, cy).

    Retourne la largeur dessinée (0 si difficulté absente/inconnue,
    la validation refuse ce cas pour le format deux pays).
    """
    style = DIFFICULTY_STYLES.get(difficulty or "")
    if style is None:
        return 0
    text, fill, ink = style
    font = _font(font_size)
    width = draw.textlength(text, font=font) + 44
    height = font_size + 24
    draw.rounded_rectangle(
        [cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2],
        radius=height / 2, fill=fill, outline=(255, 255, 255), width=3)
    draw.text((cx, cy + 1), text, font=font, fill=ink, anchor="mm")
    return width


def _draw_category_header(draw, tip: Tip, category: int, accent) -> None:
    row = tip.recap_table[category]
    label = f"TIP {category + 1} · {row.category.upper()}"
    # Étiquette de difficulté intégrée à droite du libellé, dans le
    # même bandeau jaune : visible dès que le tip est donné, sans
    # prendre de hauteur ni gêner les colonnes.
    badge_text = DIFFICULTY_STYLES.get(row.difficulty or "", ("",))[0]
    size = 54
    while size > 34:
        font = _font(size)
        badge_font = _font(30)
        badge_w = (draw.textlength(badge_text, font=badge_font) + 44
                   if badge_text else 0)
        gap = 26 if badge_text else 0
        width = draw.textlength(label, font=font) + gap + badge_w + 96
        if width <= WIDTH - 64:
            break
        size -= 4
    x0 = (WIDTH - width) / 2
    draw.rounded_rectangle([x0, 262, x0 + width, 344], radius=41,
                           fill=(255, 205, 40))
    label_w = draw.textlength(label, font=font)
    draw.text((x0 + 48 + label_w / 2, 305), label, font=font,
              fill=(30, 22, 8), anchor="mm")
    if badge_text:
        _difficulty_badge(draw, row.difficulty,
                          x0 + 48 + label_w + gap + badge_w / 2, 303)
    _draw_tip_progress(draw, tip, category, y=388)


def _draw_column_header(image, draw, tip: Tip, side: int, box,
                        cache_dir: Path) -> None:
    code = tip.countries[side]
    flag = flag_image(code, 120, 90, cache_dir)
    cx = (box[0] + box[2]) // 2
    image.paste(flag, (cx - 60, box[1] + 16), flag)
    draw = ImageDraw.Draw(image)
    name = country_name(code).upper()
    draw.text((cx, box[1] + 140), name,
              font=_font(44 if len(name) <= 9 else 36),
              fill=(255, 255, 255), anchor="mm")


def _sticker(source: Image.Image, size=(360, 480), angle=-3.0,
             pop: float = 1.0) -> Image.Image:
    """Cliché/sticker : photo bordée de blanc, inclinée, ombre portée.

    ``pop`` 0..1 : échelle d'apparition (dépasse légèrement puis se
    pose) ; le flash est dessiné par l'appelant.
    """
    scale = 0.55 + 0.55 * pop if pop < 0.8 else 1.10 - 0.10 * (pop - 0.8) / 0.2
    # Contain, pas cover : le panneau entier reste lisible, jamais rogné.
    fit = min(size[0] / source.width, size[1] / source.height) * scale
    w, h = max(1, round(source.width * fit)), max(1, round(source.height * fit))
    photo = source.convert("RGB").resize((w, h), Image.LANCZOS)
    border = 14
    card = Image.new("RGBA", (w + 2 * border, h + 2 * border),
                     (255, 255, 255, 255))
    card.paste(photo, (border, border))
    shadow = Image.new("RGBA", card.size, (0, 0, 0, 110))
    canvas = Image.new("RGBA", (card.width + 90, card.height + 90),
                       (0, 0, 0, 0))
    canvas.paste(shadow, (52, 56), shadow)
    canvas.paste(card, (38, 38), card)
    return canvas.rotate(angle, resample=Image.BICUBIC, expand=True)


def _scene_visual_image(tip: Tip, scene: Scene,
                        cache_dir: Path) -> Image.Image | None:
    """Image d'un indice : vraie photo du cache d'abord, sinon graphique."""
    if scene.visual not in FORCED_GRAPHIC_VISUALS:
        cached = find_cached_image(tip, scene, cache_dir)
        if cached is not None:
            try:
                with Image.open(cached) as photo:
                    return photo.convert("RGB").copy()
            except Exception:
                pass
    return make_graphic(scene.visual, (784, 600), tip, cache_dir)


def _draw_two_countries_scene(image, tip: Tip, scene: Scene,
                              cache_dir: Path, pop: float = 1.0):
    """Deux colonnes : l'indice annoncé poppe, l'autre côté reste posé."""
    position = _clue_position(tip, scene)
    assert position is not None
    category, side = position
    draw = ImageDraw.Draw(image)
    accent = tuple(min(255, c + 90)
                   for c in FORMAT_COLORS.get(tip.format, (30, 30, 30)))
    _draw_category_header(draw, tip, category, accent)
    clue_scenes = [sc for sc in tip.scenes if sc.visual != ROULETTE_VISUAL]
    for col, box in enumerate(_column_boxes()):
        # Panneau translucide : le logo filigrane reste perceptible
        # derrière les colonnes, ses pins entiers dans la gouttière
        # centrale, sans nuire aux photos.
        panel = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        panel_draw = ImageDraw.Draw(panel)
        panel_draw.rounded_rectangle(
            box, radius=36,
            fill=tuple(max(0, c - 18) for c in
                       FORMAT_COLORS[tip.format]) + (COLUMN_PANEL_ALPHA,),
            outline=accent + (255,), width=4)
        image.paste(panel, (0, 0), panel)
        draw = ImageDraw.Draw(image)
        _draw_column_header(image, draw, tip, col, box, cache_dir)
        draw = ImageDraw.Draw(image)
        revealed = col < side or col == side
        cx = (box[0] + box[2]) // 2
        if not revealed:
            draw.text((cx, 900), "?", font=_font(170),
                      fill=(255, 255, 255, 120), anchor="mm")
            continue
        col_scene = clue_scenes[category * 2 + col]
        source = _scene_visual_image(tip, col_scene, cache_dir)
        if source is None:
            _placeholder(draw, (box[0] + 24, 700, box[2] - 24, 1150),
                         col_scene.visual, accent)
            continue
        is_current = col == side
        sticker = _sticker(source, angle=-3.0 if col == 0 else 3.0,
                           pop=pop if is_current else 1.0)
        image.paste(sticker, (cx - sticker.width // 2,
                              900 - sticker.height // 2), sticker)
        draw = ImageDraw.Draw(image)
        if is_current and pop < 1.0:
            # Flash d'apparition, s'estompe avec le pop.
            flash = Image.new("RGBA", (box[2] - box[0], 640),
                              (255, 255, 255, int(120 * (1 - pop))))
            image.paste(flash, (box[0], 620), flash)
            draw = ImageDraw.Draw(image)
        value = tip.recap_table[category].values[col]
        # Pastille bornée à la colonne : police réduite si la valeur
        # est longue, jamais de débordement sur l'autre pays.
        font, lines, _ = _fit_cell_text(draw, value, 400, 84,
                                        start_size=64, min_size=30)
        text_w = max(draw.textlength(line, font=font) for line in lines)
        chip_w = min(460, text_w + 80)
        draw.rounded_rectangle([cx - chip_w / 2, 1172, cx + chip_w / 2, 1272],
                               radius=50, fill=(255, 205, 40)
                               if is_current else (255, 255, 255))
        _draw_cell_text(draw, value, cx, 1224, chip_w - 48, 84,
                        (30, 22, 8), start_size=64, min_size=30)
    return image


RECAP_VARIANTS = ("multiline", "large", "inverted")


def _recap_scene(tip: Tip, category: int, col: int) -> Scene | None:
    """Scène d'indice correspondant à une cellule du tableau récap."""
    clue_scenes = [sc for sc in tip.scenes if sc.visual != ROULETTE_VISUAL]
    index = category * 2 + col
    return clue_scenes[index] if 0 <= index < len(clue_scenes) else None


def _draw_recap_cell(image, tip: Tip, category: int, col: int,
                     cache_dir: Path, box: tuple[int, int, int, int],
                     value_size: int = 68) -> None:
    """Cellule récap : vignette du visuel déjà montré + texte court.

    Retour Jean-Guy (2026-12-31) : revoir les deux images du tip dans
    le tableau, pas seulement lire la description (« 3 characters »
    / « 2 characters »). La vignette réutilise exactement la source
    de la scène d'indice (vraie photo du cache, sinon carte
    graphique originale, ex. SALIDA/SAÍDA), en contain pour ne rien
    rogner du panneau ; le texte court reste en complément sous la
    vignette. Sans visuel disponible, repli texte seul centré.
    """
    x, y, w, h = box
    cx = x + w // 2
    value = tip.recap_table[category].values[col]
    scene = _recap_scene(tip, category, col)
    source = (_scene_visual_image(tip, scene, cache_dir)
              if scene is not None else None)
    draw = ImageDraw.Draw(image)
    if source is None:
        _draw_cell_text(draw, value, cx, y + h // 2,
                        w - 36, h - 48, (30, 22, 8),
                        start_size=value_size, min_size=30)
        return
    text_h = 68 if h >= 240 else 52
    pad = 14
    thumb_max_w = w - 2 * pad - 12  # bordure blanche de 6 px incluse
    thumb_max_h = h - text_h - pad - 12
    fit = min(thumb_max_w / source.width, thumb_max_h / source.height)
    tw = max(1, round(source.width * fit))
    th = max(1, round(source.height * fit))
    thumb = source.convert("RGB").resize((tw, th), Image.LANCZOS)
    card = Image.new("RGB", (tw + 12, th + 12), (255, 255, 255))
    card.paste(thumb, (6, 6))
    thumb_x = cx - card.width // 2
    thumb_y = y + pad + max(0, (thumb_max_h + 12 - card.height) // 2)
    image.paste(card, (thumb_x, thumb_y))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        [thumb_x, thumb_y, thumb_x + card.width - 1,
         thumb_y + card.height - 1],
        radius=10, outline=(90, 70, 90), width=3)
    _draw_cell_text(draw, value, cx, y + h - text_h // 2 - 10,
                    w - 28, text_h, (30, 22, 8),
                    start_size=min(value_size, 48), min_size=28)


def _draw_recap_table(image, tip: Tip, cache_dir: Path,
                      filled: int | None = None,
                      current: int | None = None,
                      variant: str = "multiline"):
    """Tableau récap complet dès le départ, ligne parlée surlignée.

    Une ligne par catégorie, une colonne par pays (drapeaux en en-tête).
    ``current`` = ligne dont la voix parle : fond jaune + contour fort ;
    les autres lignes restent entièrement visibles sur fond blanc.
    ``filled`` est conservé pour compatibilité mais ignoré : plus de
    remplissage progressif ni de « · · · » (retour Jean-Guy 2026-12-30).
    Tout texte de cellule est wrappé/réduit pour rester dans sa
    cellule (``_fit_cell_text``). Variantes à comparer (Jean-Guy,
    2026-12-31) : ``multiline`` (défaut, texte sur plusieurs lignes),
    ``large`` (tableau agrandi pleine largeur/hauteur), ``inverted``
    (pays sur le côté en lignes, indices en colonnes).
    """
    if variant == "inverted":
        return _draw_recap_table_inverted(image, tip, cache_dir, current)
    draw = ImageDraw.Draw(image)
    accent = tuple(min(255, c + 90)
                   for c in FORMAT_COLORS.get(tip.format, (30, 30, 30)))
    if variant == "large":
        x0, x1 = 24, WIDTH - 24
        cat_w = 250
        header_h = 230
        row_h = 350 if len(tip.recap_table) <= 2 else 250
        y0 = 445
        value_size = 76
    else:
        x0, x1 = 48, WIDTH - 48
        cat_w = 300
        header_h = 210
        row_h = 270 if len(tip.recap_table) <= 2 else 190
        y0 = 470
        value_size = 68
    col_w = (x1 - x0 - cat_w) // 2
    # En-tête : catégorie vide + drapeau et nom par pays.
    draw.rounded_rectangle([x0, y0, x1, y0 + header_h], radius=28,
                           fill=tuple(max(0, c - 18) for c in
                                      FORMAT_COLORS[tip.format]),
                           outline=accent, width=4)
    for col in range(2):
        cx = x0 + cat_w + col * col_w + col_w // 2
        flag = flag_image(tip.countries[col], 144, 108, cache_dir)
        image.paste(flag, (cx - 72, y0 + 18), flag)
        draw = ImageDraw.Draw(image)
        name = country_name(tip.countries[col]).upper()
        _draw_cell_text(draw, name, cx, y0 + header_h - 42,
                        col_w - 24, 64, (255, 255, 255),
                        start_size=42, min_size=26)
    for i, row in enumerate(tip.recap_table):
        y = y0 + header_h + 14 + i * (row_h + 14)
        is_current = current is not None and i == current
        draw.rounded_rectangle(
            [x0, y, x1, y + row_h], radius=28,
            fill=(255, 205, 40) if is_current else (255, 255, 255),
            outline=(255, 255, 255) if is_current else accent,
            width=8 if is_current else 4)
        # Libellé de catégorie + pastille de difficulté centrés
        # ensemble, en bloc, verticalement dans la ligne et sur le
        # même axe horizontal (retours Jean-Guy 2026-12-30/31 : le
        # libellé collé vers le haut, puis la pastille « easy » non
        # centrée avec le titre de la ligne, effet bizarre).
        cat_font, cat_lines, line_h = _fit_cell_text(
            draw, row.category, cat_w - 48, row_h - 110,
            start_size=46, min_size=28)
        badge_h, badge_gap = 50, 14  # font_size 26 + 24 de marge
        block_h = len(cat_lines) * line_h + badge_gap + badge_h
        block_top = y + (row_h - block_h) / 2
        cat_cx = x0 + cat_w // 2
        for j, line in enumerate(cat_lines):
            draw.text((cat_cx, block_top + line_h / 2 + j * line_h),
                      line, font=cat_font, fill=(30, 22, 8),
                      anchor="mm")
        _difficulty_badge(
            draw, row.difficulty, cat_cx,
            block_top + len(cat_lines) * line_h + badge_gap
            + badge_h / 2, font_size=26)
        for col in range(2):
            # Vignette du visuel du tip + texte court en complément
            # (Jean-Guy, 2026-12-31), pas le texte seul.
            _draw_recap_cell(
                image, tip, i, col, cache_dir,
                (x0 + cat_w + col * col_w, y, col_w, row_h),
                value_size=value_size)
            draw = ImageDraw.Draw(image)
    return image


def _draw_recap_table_inverted(image, tip: Tip, cache_dir: Path,
                               current: int | None = None):
    """Variante inversée : pays sur le côté (lignes), indices en colonnes.

    La colonne de l'indice dont la voix parle est surlignée en jaune.
    Mêmes garanties anti-débordement (``_fit_cell_text`` partout).
    """
    draw = ImageDraw.Draw(image)
    accent = tuple(min(255, c + 90)
                   for c in FORMAT_COLORS.get(tip.format, (30, 30, 30)))
    x0, x1 = 48, WIDTH - 48
    country_w = 300
    n = len(tip.recap_table)
    col_w = (x1 - x0 - country_w) // max(1, n)
    header_h = 210
    row_h = 270
    y0 = 470
    # En-tête : coin vide + une colonne par indice (catégorie + difficulté).
    draw.rounded_rectangle([x0, y0, x1, y0 + header_h], radius=28,
                           fill=tuple(max(0, c - 18) for c in
                                      FORMAT_COLORS[tip.format]),
                           outline=accent, width=4)
    for i, row in enumerate(tip.recap_table):
        cx = x0 + country_w + i * col_w + col_w // 2
        # Catégorie + pastille centrées en bloc dans l'en-tête,
        # même axe (retour Jean-Guy 2026-12-31).
        cat_font, cat_lines, line_h = _fit_cell_text(
            draw, row.category, col_w - 32, header_h - 90,
            start_size=46, min_size=28)
        badge_h, badge_gap = 50, 14
        block_h = len(cat_lines) * line_h + badge_gap + badge_h
        block_top = y0 + (header_h - block_h) / 2
        for j, line in enumerate(cat_lines):
            draw.text((cx, block_top + line_h / 2 + j * line_h),
                      line, font=cat_font, fill=(255, 255, 255),
                      anchor="mm")
        _difficulty_badge(
            draw, row.difficulty, cx,
            block_top + len(cat_lines) * line_h + badge_gap
            + badge_h / 2, font_size=26)
    # Une ligne par pays : drapeau + nom à gauche, valeurs par indice.
    for col in range(2):
        y = y0 + header_h + 14 + col * (row_h + 14)
        draw.rounded_rectangle(
            [x0, y, x1, y + row_h], radius=28,
            fill=(255, 255, 255), outline=accent, width=4)
        if current is not None and 0 <= current < n:
            hx = x0 + country_w + current * col_w
            draw.rounded_rectangle(
                [hx + 6, y + 6, hx + col_w - 6, y + row_h - 6],
                radius=22, fill=(255, 205, 40))
        flag = flag_image(tip.countries[col], 144, 108, cache_dir)
        flag_x = x0 + country_w // 2 - 72
        image.paste(flag, (flag_x, y + 34), flag)
        draw = ImageDraw.Draw(image)
        # Contour : drapeau à dominante blanche (Pologne) sur fond blanc.
        draw.rounded_rectangle([flag_x, y + 34, flag_x + 144, y + 142],
                               radius=10, outline=(170, 160, 170), width=3)
        _draw_cell_text(
            draw, country_name(tip.countries[col]).upper(),
            x0 + country_w // 2, y + row_h - 62,
            country_w - 32, 70, (30, 22, 8),
            start_size=42, min_size=26)
        for i, row in enumerate(tip.recap_table):
            _draw_recap_cell(
                image, tip, i, col, cache_dir,
                (x0 + country_w + i * col_w, y, col_w, row_h),
                value_size=68)
            draw = ImageDraw.Draw(image)
    return image

def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _ease_out_back(t: float, overshoot: float = 1.9) -> float:
    """Pop avec léger dépassement, pour les révélations de l'ouverture."""
    t = _clamp01(t)
    return 1 + (overshoot + 1) * (t - 1) ** 3 + overshoot * (t - 1) ** 2


def _bounce_drop(t: float) -> float:
    """Chute avec rebond amorti (0 = en haut, 1 = posé)."""
    t = _clamp01(t)
    if t < 0.55:
        return (t / 0.55) ** 2
    return 1 - 0.16 * math.sin((t - 0.55) / 0.45 * math.pi) * (1 - t)


def _draw_opening_animation(image: Image.Image, tip: Tip,
                            elapsed: float, duration: float) -> None:
    """Animation post-roulette pendant le hook parlé (mode voix).

    Le défilement s'arrête vers 2,6 s alors que le hook dure ~9 s :
    sans rien, l'écran restait figé ~7 s avant le premier tip
    (retour Jean-Guy 2026-12-31). Phases calées en fraction de la
    durée du segment, donc synchronisées en proportion sur les
    phrases du hook quelle que soit la paire de pays :

    - les drapeaux choisis pulsent (anneau jaune qui s'étend), le
      « VS » respire ;
    - les deux pins corail/violet tombent en rebond, puis le titre
      « TELL THEM APART » se révèle mot à mot en pop, sur « Do you
      know how to tell them apart? » ;
    - le titre s'efface en rétrécissant et le bandeau « TODAY · N
      CLUES » poppe sur « Today, two clues… », segments des tips se
      remplissant un à un jusqu'à l'arrivée du tip 1.

    Identité inchangée : mêmes pins, même jaune, zone libre entre les
    drapeaux et le bandeau sous-titre ; la progression « N TIPS »
    statique est remplacée par les segments animés du bandeau.
    """
    if duration <= 0:
        return
    f = _clamp01(elapsed / duration)
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # --- Drapeaux choisis : anneau pulsant + voisins qui s'estompent
    if f > 0.24:
        phase = ((elapsed - ROULETTE_SPIN_SECONDS) % 1.4) / 1.4
        grow = 6 + 26 * phase
        alpha = round(135 * (1 - phase) * _clamp01((f - 0.24) / 0.05))
        for cx in (304, 776):  # centres des drapeaux choisis (frame)
            draw.rounded_rectangle(
                [cx - 176 - grow, 630 - 134 - grow,
                 cx + 176 + grow, 630 + 134 + grow],
                radius=38, outline=(255, 205, 40, alpha), width=7)
        # « VS » qui respire, redessiné par-dessus celui de la roulette.
        radius = 80 + 5 * math.sin(elapsed * 4.2)
        draw.ellipse([WIDTH // 2 - radius, 630 - radius,
                      WIDTH // 2 + radius, 630 + radius],
                     fill=(255, 205, 40, 255))
        draw.text((WIDTH // 2, 634), "VS", font=_font(72),
                  fill=(30, 22, 8, 255), anchor="mm")
    # Voisins déjà estompés par la roulette elle-même : pas de voile
    # par-dessus (essai visuel 2026-12-31 : les rectangles se voyaient).

    # --- Pins corail/violet : chute en rebond, puis léger flottement
    pin_t = _clamp01((f - 0.235) / 0.13)
    title_fade = _clamp01((f - 0.60) / 0.08)  # 0 visible, 1 effacé
    if pin_t > 0 and title_fade < 1:
        for i, (cx, color) in enumerate(
                ((452, PIN_CORAL), (628, PIN_VIOLET))):
            drop = _bounce_drop(_clamp01(pin_t * 1.15 - i * 0.12))
            bob = 5 * math.sin(elapsed * 3.1 + i * 1.7) if drop >= 0.99 else 0
            cy = 972 + 118 * drop + bob - 26 * title_fade
            alpha = round(255 * (1 - title_fade))
            _draw_pin(draw, cx, cy, 64, color + (alpha,),
                      hole=(255, 255, 255, alpha))

    # --- Titre TELL THEM APART : pop mot à mot sur la question
    if title_fade < 1:
        words = TWO_COUNTRIES_TITLE.upper().split()
        base_size = 90
        measure = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        widths = [measure.textlength(w, font=_font(base_size))
                  for w in words]
        gap = 30
        total_w = sum(widths) + gap * (len(words) - 1)
        x = (WIDTH - total_w) / 2
        shrink = 1 - 0.18 * title_fade
        for i, (word, word_w) in enumerate(zip(words, widths)):
            pop = _clamp01((f - (0.265 + i * 0.08)) / 0.045)
            if pop > 0:
                scale = max(0.05, _ease_out_back(pop)) * shrink
                font = _font(max(12, round(base_size * scale)))
                alpha = round(255 * min(1.0, pop * 2) * (1 - title_fade))
                cx = x + word_w / 2
                cy = 1236 - 30 * title_fade
                draw.text((cx + 4, cy + 5), word, font=font,
                          fill=(20, 8, 24, round(alpha * 0.55)),
                          anchor="mm")
                draw.text((cx, cy), word, font=font,
                          fill=(255, 226, 150, alpha), anchor="mm")
            x += word_w + gap

    # --- Bandeau TODAY · N CLUES + segments, sur « Today, two clues… »
    banner_t = _clamp01((f - 0.635) / 0.05)
    if banner_t > 0:
        n = max(1, len(tip.recap_table))
        label = f"TODAY · {n} CLUE" + ("S" if n != 1 else "")
        scale = max(0.05, _ease_out_back(banner_t)) \
            * (1 + 0.014 * math.sin(elapsed * 3.4))
        font = _font(max(12, round(64 * scale)))
        text_w = draw.textlength(label, font=font)
        pill_w, pill_h = text_w + 116 * scale, 108 * scale
        cx, cy = WIDTH // 2, 1218
        draw.rounded_rectangle(
            [cx - pill_w / 2, cy - pill_h / 2,
             cx + pill_w / 2, cy + pill_h / 2],
            radius=pill_h / 2, fill=(255, 205, 40, 255),
            outline=(255, 255, 255, 255), width=5)
        draw.text((cx, cy + 3), label, font=font,
                  fill=(30, 22, 8, 255), anchor="mm")
        # Segments des tips : se remplissent un à un, le dernier juste
        # avant l'arrivée du tip 1 (pont visuel vers la suite).
        seg_total_w, seg_gap, seg_h, seg_y = 560, 16, 20, 1338
        seg_w = (seg_total_w - seg_gap * (n - 1)) / n
        fill_progress = _clamp01((f - 0.70) / 0.27) * n
        for i in range(n):
            x0 = WIDTH // 2 - seg_total_w / 2 + i * (seg_w + seg_gap)
            draw.rounded_rectangle(
                [x0, seg_y, x0 + seg_w, seg_y + seg_h], radius=seg_h / 2,
                fill=(255, 255, 255, 72))
            filled = _clamp01(fill_progress - i)
            if filled > 0:
                draw.rounded_rectangle(
                    [x0, seg_y, x0 + seg_w * filled, seg_y + seg_h],
                    radius=seg_h / 2,
                    fill=(PIN_CORAL if i % 2 == 0 else PIN_VIOLET)
                    + (255,))
    image.paste(overlay, (0, 0), overlay)


def render_scene_frame(tip: Tip, scene: Scene, index: int, total: int,
                       cache_dir: Path, subtitle_text: str | None = None,
                       voiced: bool = False,
                       roulette_progress: float = 1.0,
                       pop_progress: float = 1.0,
                       background_variant: str = DEFAULT_BACKGROUND,
                       opening_elapsed: float | None = None,
                       opening_duration: float | None = None
                       ) -> Image.Image:
    two = _is_two_countries(tip)
    image, draw, accent = _base_frame(
        tip, f"{index}/{total}", background_variant=background_variant,
        show_matchup=scene.visual != ROULETTE_VISUAL, cache_dir=cache_dir)
    if _clue_position(tip, scene) is not None:
        _draw_two_countries_scene(image, tip, scene, cache_dir,
                                  pop=pop_progress)
        draw = ImageDraw.Draw(image)
        if voiced:
            _draw_subtitle_band(
                draw, subtitle_text or scene.voiceover, accent, top=1435)
        else:
            _draw_wrapped(draw, scene.voiceover, _font(58), MARGIN, 1435,
                          WIDTH - 2 * MARGIN, (255, 255, 255))
        _draw_footer(image, tip)
        return image
    box = (MARGIN, 300, WIDTH - MARGIN, 1050) if two else \
        (MARGIN, 430, WIDTH - MARGIN, 1180)
    box_size = (box[2] - box[0], box[3] - box[1])
    graphic = None
    if scene.visual in FORCED_GRAPHIC_VISUALS:
        graphic = make_graphic(scene.visual, box_size, tip, cache_dir,
                               progress=roulette_progress)
    cached = None if graphic is not None else find_cached_image(
        tip, scene, cache_dir)
    if graphic is not None:
        if graphic.mode == "RGBA":  # roulette transparente, sans cage
            image.paste(graphic, (box[0], box[1]), graphic)
        else:
            image.paste(graphic, (box[0], box[1]))
        if scene.visual != ROULETTE_VISUAL:  # roulette : aucun cadre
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

    if voiced:
        # Le badge réponse passe entre l'image et le bandeau sous-titre.
        if scene.answer:
            draw.rounded_rectangle(
                [MARGIN, 1204, MARGIN + 220, 1292], radius=24,
                fill=(255, 255, 255))
            draw.text((MARGIN + 110, 1248), scene.answer, font=_font(50),
                      fill=(30, 30, 30), anchor="mm")
        if two and scene.visual == ROULETTE_VISUAL \
                and opening_elapsed is not None \
                and opening_duration is not None:
            # Ouverture animée après l'arrêt de la roulette (titre,
            # pins, bandeau clues) : remplace la progression statique.
            _draw_opening_animation(image, tip, opening_elapsed,
                                    opening_duration)
            draw = ImageDraw.Draw(image)
        elif two:
            _draw_tip_progress(draw, tip, -1, y=1140)
        _draw_subtitle_band(
            draw, subtitle_text or scene.voiceover, accent,
            top=1435 if two else (1330 if scene.answer else 1260))
        _draw_footer(image, tip)
        return image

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


def render_recap_frame(tip: Tip, total: int, index: int | None = None,
                       subtitle_text: str | None = None,
                       voiced: bool = False, segment: str = "recap",
                       cache_dir: Path | None = None,
                       recap_step: int | None = None,
                       background_variant: str = DEFAULT_BACKGROUND,
                       recap_variant: str = "multiline"
                       ) -> Image.Image:
    """Frame récap/CTA. Deux pays : tableau complet dès le départ.

    ``recap_step`` = ligne dont la voix parle (0-based, surlignée) en
    mode voix ; None = tableau complet sans surlignage (sans voix).
    """
    two = _is_two_countries(tip)
    image, draw, accent = _base_frame(
        tip, f"{index if index is not None else total}/{total}",
        background_variant=background_variant, cache_dir=cache_dir)
    if voiced and segment == "cta":
        draw.text((MARGIN, 330 if two else 470),
                  "À TOI DE JOUER" if tip.language == "fr" else "YOUR TURN",
                  font=_font(52), fill=(255, 226, 150))
        if two:
            _draw_tip_progress(draw, tip, len(tip.recap_table) - 1, y=420)
        card_y = 500 if two else 620
        draw.rounded_rectangle([MARGIN, card_y, WIDTH - MARGIN, card_y + 620],
                               radius=36, fill=(255, 255, 255))
        _draw_wrapped(draw, tip.cta, _font(68), MARGIN + 56, card_y + 90,
                      WIDTH - 2 * MARGIN - 112, (30, 30, 30))
        if two:
            _draw_logo(image, WIDTH // 2 - 110, 1240, size=110, alpha=235)
        if subtitle_text and subtitle_text != tip.cta:
            _draw_subtitle_band(draw, subtitle_text, accent,
                                top=1435 if two else 1240)
        _draw_footer(image, tip)
        return image
    draw.text((MARGIN, 300 if two else 420),
              "À RETENIR" if tip.language == "fr" else "REMEMBER",
              font=_font(52), fill=(255, 226, 150))
    if two:
        _draw_tip_progress(
            draw, tip,
            recap_step if recap_step is not None
            else len(tip.recap_table) - 1, y=388)
    if _two_countries_layout(tip):
        _draw_recap_table(image, tip, cache_dir or Path("cache"),
                          current=recap_step, variant=recap_variant)
        draw = ImageDraw.Draw(image)
        if voiced:
            if subtitle_text:
                _draw_subtitle_band(draw, subtitle_text, accent, top=1435)
            _draw_footer(image, tip)
            return image
        row_h = 270 if len(tip.recap_table) <= 2 else 190
        table_bottom = 470 + 210 + 14 + len(tip.recap_table) * (row_h + 14)
        y = max(table_bottom + 30, 1120)
        draw.rounded_rectangle([MARGIN, y, WIDTH - MARGIN, y + 240],
                               radius=36, fill=(255, 255, 255))
        _draw_wrapped(draw, tip.cta, _font(44), MARGIN + 48, y + 36,
                      WIDTH - 2 * MARGIN - 96, (30, 30, 30))
        return image
    y = _draw_wrapped(draw, tip.recap, _font(72), MARGIN, 580,
                      WIDTH - 2 * MARGIN, (255, 255, 255))
    if voiced:
        # Le récap reste l'élément visuel ; le bandeau ne porte que la
        # traduction quand elle diffère du texte affiché.
        if subtitle_text and subtitle_text != tip.recap:
            _draw_subtitle_band(draw, subtitle_text, accent,
                                top=max(1240, y + 80))
        return image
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


def render_frames(tip: Tip, out_dir: Path, cache_dir: Path,
                  durations: list[float] | None = None,
                  subtitle_texts: list[str] | None = None,
                  voiced: bool = False) -> list[Frame]:
    """Écrit une frame PNG par scène + récap (+ CTA en mode voix).

    Sans ``durations``, les durées sont estimées au nombre de mots (mode
    sans voix). En mode voix, ``durations`` et ``subtitle_texts`` viennent
    du plan de narration : une entrée par scène, puis un récap par
    catégorie (tableau deux pays) ou un récap unique, puis CTA.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    recap_count = len(tip.recap_table) if _two_countries_layout(tip) else 1
    expected = len(tip.scenes) + (recap_count + 1 if voiced else 1)
    if durations is None:
        durations = scene_durations(tip)
    if len(durations) != expected:
        raise ValueError(
            f"{len(durations)} durées pour {expected} frames attendues")
    if subtitle_texts is not None and len(subtitle_texts) != expected:
        raise ValueError(
            f"{len(subtitle_texts)} sous-titres pour {expected} frames")
    total = expected
    frames: list[Frame] = []
    for i, scene in enumerate(tip.scenes, 1):
        subtitle = subtitle_texts[i - 1] if subtitle_texts else None
        if scene.visual == ROULETTE_VISUAL:
            # Scène animée : sous-frames sur toute la durée de la scène.
            # Durées en unités de 1/30 s (grille de l'assemblage ffmpeg)
            # pour que la somme reste celle du segment, sans rognage.
            # Vraie cadence ROULETTE_FPS sur toute la durée du hook
            # (avant : plafond 90 sous-frames, soit ~9,5 fps effectifs
            # et une image figée après l'arrêt des drapeaux).
            steps = max(15, round(durations[i - 1] * ROULETTE_FPS))
            total_units = max(steps, round(durations[i - 1] * 30))
            base_units, extra = divmod(total_units, steps)
            elapsed = 0.0
            for step in range(steps):
                units = base_units + (1 if step < extra else 0)
                step_duration = units / 30
                elapsed += step_duration
                path = out_dir / f"frame_{i:02d}_{scene.visual}_{step:03d}.png"
                render_scene_frame(
                    tip, scene, i, total, cache_dir,
                    subtitle_text=subtitle, voiced=voiced,
                    roulette_progress=min(
                        1.0, elapsed / ROULETTE_SPIN_SECONDS),
                    opening_elapsed=elapsed - step_duration / 2,
                    opening_duration=durations[i - 1]).save(path)
                frames.append(Frame(path=path, duration=step_duration,
                                    label=scene.visual))
            continue
        if _clue_position(tip, scene) is not None and durations[i - 1] > 1.0:
            # Mini-animation pop/flash du sticker à l'annonce de
            # l'indice, puis frame posée ; somme = durée du segment.
            steps = round(POP_SECONDS * POP_FPS)
            pop_units = round(POP_SECONDS * 30)
            total_units = round(durations[i - 1] * 30)
            base_units, extra = divmod(pop_units, steps)
            for step in range(steps):
                units = base_units + (1 if step < extra else 0)
                path = out_dir / f"frame_{i:02d}_{scene.visual}_pop{step:02d}.png"
                render_scene_frame(
                    tip, scene, i, total, cache_dir,
                    subtitle_text=subtitle, voiced=voiced,
                    pop_progress=(step + 1) / steps).save(path)
                frames.append(Frame(path=path, duration=units / 30,
                                    label=scene.visual))
            path = out_dir / f"frame_{i:02d}_{scene.visual}.png"
            render_scene_frame(tip, scene, i, total, cache_dir,
                               subtitle_text=subtitle,
                               voiced=voiced).save(path)
            frames.append(Frame(
                path=path, duration=(total_units - pop_units) / 30,
                label=scene.visual))
            continue
        path = out_dir / f"frame_{i:02d}_{scene.visual}.png"
        render_scene_frame(tip, scene, i, total, cache_dir,
                           subtitle_text=subtitle, voiced=voiced).save(path)
        frames.append(Frame(path=path, duration=durations[i - 1], label=scene.visual))
    recap_steps = recap_count if voiced else 1
    for step in range(recap_steps):
        recap_index = len(tip.scenes) + 1 + step
        suffix = f"_{step + 1}" if recap_steps > 1 else ""
        recap_path = out_dir / f"frame_{recap_index:02d}_recap{suffix}.png"
        recap_subtitle = (subtitle_texts[recap_index - 1]
                          if subtitle_texts else None)
        render_recap_frame(
            tip, total, index=recap_index,
            subtitle_text=recap_subtitle, voiced=voiced,
            segment="recap", cache_dir=cache_dir,
            recap_step=step if voiced and _two_countries_layout(tip)
            else None).save(recap_path)
        frames.append(Frame(path=recap_path,
                            duration=durations[recap_index - 1],
                            label="recap"))
    if voiced:
        cta_index = len(tip.scenes) + recap_count + 1
        cta_path = out_dir / f"frame_{cta_index:02d}_cta.png"
        cta_subtitle = subtitle_texts[cta_index - 1] if subtitle_texts else None
        render_recap_frame(tip, total, index=cta_index,
                           subtitle_text=cta_subtitle, voiced=True,
                           segment="cta").save(cta_path)
        frames.append(Frame(path=cta_path, duration=durations[cta_index - 1],
                            label="cta"))
    return frames
