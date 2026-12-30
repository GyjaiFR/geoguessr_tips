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
deux pays du tip avec un « VS » central.

Format deux pays (``recap_table`` présent) : fond propre au format
(carte stylisée discrète + deux pins, logo de chaîne), haut en
« drapeau + nom VS nom + drapeau », progression des tips visible
(Tip n/N + segments), mise en page deux colonnes occupant la hauteur
utile — colonne gauche pays 1, colonne droite pays 2, en-tête de
catégorie, drapeaux officiels en tête de colonne, photos agrandies. Chaque indice
est un cliché/sticker incliné (vraie photo du cache si disponible, sinon
carte graphique) qui apparaît en mini-animation pop/flash quand il est
annoncé ; l'autre côté reste visible une fois révélé. La conclusion est
un tableau récapitulatif (une ligne par catégorie, une colonne par pays)
affiché en entier dès le départ, avec surlignage de la ligne dont la
voix parle (pas de remplissage progressif ni de points d'attente).
"""

from __future__ import annotations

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
FORMAT_LABELS = {
    "which_country": "WHICH COUNTRY?",
    "two_countries_mixed": "TWO COUNTRIES, ONE CLUE",
    "game_elements": "GEOGUESSR META",
    "regions": "REGIONS",
}

# Roulette drapeaux : cadence des sous-frames d'animation de la scène
# d'ouverture (l'assemblage ffmpeg reste à 30 fps ; les durées des
# sous-frames sont alignées sur la grille 1/30 s pour ne rien perdre à
# l'assemblage). Le défilement dure ~2,6 s, puis l'arrêt VS est tenu
# jusqu'à la fin du segment parlé.
ROULETTE_FPS = 15
ROULETTE_SPIN_SECONDS = 2.6
ROULETTE_VISUAL = "flag_roulette"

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


BACKGROUND_VARIANTS = ("map_pins", "gradient_pins", "clean_logo")
DEFAULT_BACKGROUND = "map_pins"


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
    """Logo de chaîne : deux pins qui se croisent (jaune / turquoise)."""
    overlay = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    _draw_pin(draw, size * 0.72, size * 0.72, size * 0.92,
              (64, 196, 190, alpha))
    _draw_pin(draw, size * 1.28, size * 0.72, size * 0.92,
              (255, 205, 40, alpha))
    image.paste(overlay, (x, y), overlay)


# Continents très simplifiés (lon/lat) pour le planisphère en points du
# fond two-countries : silhouettes génériques dessinées en code, aucun
# asset tiers. Juste assez reconnaissables en filigrane discret.
_CONTINENTS = [
    # Amérique du Nord
    [(-168, 66), (-140, 70), (-125, 72), (-110, 68), (-95, 69),
     (-85, 66), (-80, 62), (-78, 58), (-65, 50), (-60, 46), (-70, 42),
     (-74, 39), (-76, 35), (-81, 31), (-80, 26), (-84, 30), (-89, 30),
     (-94, 29), (-97, 26), (-97, 22), (-94, 18), (-87, 21), (-88, 16),
     (-83, 9), (-78, 8), (-83, 15), (-90, 14), (-95, 16), (-102, 18),
     (-105, 20), (-110, 24), (-114, 30), (-117, 33), (-122, 37),
     (-124, 42), (-124, 47), (-130, 54), (-145, 60), (-158, 58),
     (-165, 60)],
    # Amérique du Sud
    [(-78, 8), (-72, 12), (-64, 10), (-55, 6), (-50, 0), (-44, -3),
     (-35, -8), (-39, -13), (-40, -20), (-48, -26), (-52, -33),
     (-58, -39), (-65, -41), (-65, -45), (-67, -50), (-68, -55),
     (-71, -54), (-74, -50), (-73, -44), (-73, -37), (-71, -30),
     (-70, -20), (-70, -18), (-75, -15), (-77, -12), (-80, -5),
     (-80, 1)],
    # Afrique
    [(-6, 35), (10, 37), (20, 32), (30, 31), (33, 27), (35, 24),
     (38, 20), (40, 15), (43, 12), (48, 11), (51, 12), (48, 5),
     (42, -2), (40, -10), (38, -18), (35, -24), (32, -29), (27, -34),
     (20, -35), (17, -32), (15, -27), (13, -18), (13, -12), (9, -2),
     (9, 4), (2, 6), (-7, 4), (-13, 8), (-17, 15), (-17, 21),
     (-16, 24), (-10, 29)],
    # Europe
    [(-9, 43), (-2, 44), (-1, 46), (-5, 48), (-2, 50), (2, 51),
     (5, 53), (8, 55), (8, 57), (10, 59), (5, 60), (5, 62), (10, 64),
     (14, 67), (18, 69), (25, 71), (32, 70), (40, 67), (45, 66),
     (50, 64), (55, 60), (50, 55), (45, 52), (40, 50), (35, 48),
     (30, 46), (28, 45), (23, 40), (22, 37), (19, 40), (15, 38),
     (16, 40), (12, 44), (8, 44), (3, 43), (0, 39), (-1, 37),
     (-6, 36), (-9, 37), (-9, 40)],
    # Asie
    [(40, 67), (55, 68), (70, 72), (85, 73), (100, 77), (115, 73),
     (130, 72), (145, 72), (160, 70), (175, 66), (178, 64), (162, 60),
     (157, 52), (150, 45), (142, 42), (140, 36), (129, 33), (122, 31),
     (120, 26), (114, 22), (108, 16), (106, 9), (103, 2), (100, 6),
     (98, 10), (94, 17), (91, 22), (88, 22), (85, 19), (80, 15),
     (77, 8), (73, 18), (68, 23), (61, 25), (57, 27), (52, 26),
     (50, 24), (55, 24), (59, 22), (55, 17), (48, 14), (43, 12),
     (40, 20), (35, 28), (36, 36), (30, 36), (27, 37), (30, 41),
     (35, 45), (40, 50), (45, 55), (50, 60)],
    # Australie
    [(113, -22), (114, -28), (115, -34), (118, -35), (124, -33),
     (130, -32), (134, -33), (136, -35), (140, -38), (145, -38),
     (150, -37), (153, -30), (153, -25), (151, -20), (146, -19),
     (143, -15), (142, -11), (141, -13), (141, -17), (136, -15),
     (135, -12), (132, -11), (129, -14), (126, -14), (122, -17),
     (118, -20)],
]


def _point_in_polygon(x: float, y: float, polygon) -> bool:
    inside = False
    j = len(polygon) - 1
    for i, (xi, yi) in enumerate(polygon):
        xj, yj = polygon[j]
        if (yi > y) != (yj > y) and \
                x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _draw_planisphere(draw) -> None:
    """Planisphère en points + méridiens, discret en filigrane.

    Retour Jean-Guy 2026-12-30 : fond façon planisphère/globe avec
    deux points reliés par des tirets. Les continents en points
    turquoise restent très atténués pour ne pas nuire à la lisibilité
    des photos, drapeaux, textes et sous-titres posés par-dessus.
    """
    # Logo complet globe + pins en filigrane au centre du fond
    # (précision Jean-Guy 2026-12-30 : en haut, juste les deux pins ;
    # le logo complet vit dans le fond, plus ou moins en filigrane).
    gx, gy, gr = WIDTH // 2, 950, 310
    draw.ellipse([gx - gr, gy - gr, gx + gr, gy + gr],
                 outline=(64, 196, 190, 64), width=7)
    for frac in (0.66, 0.33):
        draw.ellipse([gx - gr * frac, gy - gr, gx + gr * frac, gy + gr],
                     outline=(64, 196, 190, 48), width=5)
    for frac in (-0.5, 0.0, 0.5):
        y = gy + gr * frac
        half = gr * math.sqrt(max(0.0, 1 - frac * frac))
        draw.arc([gx - half, y - 70, gx + half, y + 70], start=0, end=180,
                 fill=(64, 196, 190, 48), width=5)
    _draw_pin(draw, gx - 105, gy - gr + 42, 96, (64, 196, 190, 96),
              hole=(52, 18, 44, 160))
    _draw_pin(draw, gx + 105, gy - gr + 42, 96, (255, 205, 40, 96),
              hole=(52, 18, 44, 160))
    # Méridiens/parallèles d'un grand globe centré derrière le contenu.
    cx, cy, rx, ry = WIDTH // 2, 940, 540, 660
    for frac in (1.0, 0.72, 0.42):
        draw.ellipse([cx - rx * frac, cy - ry, cx + rx * frac, cy + ry],
                     outline=(64, 196, 190, 42), width=3)
    for frac in (-0.66, -0.33, 0.0, 0.33, 0.66):
        y = cy + ry * frac
        half = rx * math.sqrt(max(0.0, 1 - frac * frac))
        draw.arc([cx - half, y - 90, cx + half, y + 90], start=0, end=180,
                 fill=(64, 196, 190, 36), width=3)
    # Continents en points (projection équirectangulaire simplifiée,
    # grille quasi carrée et décalée d'une ligne sur deux pour que les
    # silhouettes se lisent sans effet de lignes horizontales).
    row = 0
    lat = 74.0
    while lat > -60:
        lon = -177.0 + (3.0 if row % 2 else 0.0)
        while lon < 180:
            if any(_point_in_polygon(lon, lat, continent)
                   for continent in _CONTINENTS):
                x = 30 + (lon + 180) / 360 * (WIDTH - 60)
                y = 280 + (78 - lat) / 145 * 1040
                r = 5
                draw.ellipse([x - r, y - r, x + r, y + r],
                             fill=(120, 220, 210, 74))
            lon += 6.0
        lat -= 3.6
        row += 1
    # Deux pins reliés par un arc en tirets, dans la zone basse libre
    # (sous le bandeau sous-titre, au-dessus de la signature).
    start, end, control = (140, 1695), (WIDTH - 140, 1695), (WIDTH // 2, 1470)
    points = []
    for i in range(61):
        t = i / 60
        x = (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] \
            + t ** 2 * end[0]
        y = (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] \
            + t ** 2 * end[1]
        points.append((x, y))
    for i in range(0, len(points) - 3, 6):
        draw.line([points[i], points[i + 3]],
                  fill=(255, 205, 40, 170), width=6)
    _draw_pin(draw, start[0], start[1] - 18, 52, (64, 196, 190, 235),
              hole=(52, 18, 44, 255))
    _draw_pin(draw, end[0], end[1] - 18, 52, (255, 205, 40, 235),
              hole=(52, 18, 44, 255))


def _two_countries_background(variant: str = DEFAULT_BACKGROUND) -> Image.Image:
    """Fond propre au format deux pays, discret sous le contenu.

    Trois variantes comparables (maquettes) : ``map_pins``
    planisphère/globe stylisé en points + deux pins reliés en tirets
    (direction validée par Jean-Guy 2026-12-30), ``gradient_pins``
    dégradé prune→bleu nuit + pins, ``clean_logo`` fond uni + logo en
    filigrane.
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
    else:  # map_pins, variante retenue : planisphère/globe + pins
        top, bottom = (76, 26, 60), (30, 24, 66)  # prune → bleu nuit
        image = Image.new("RGB", (WIDTH, HEIGHT), top)
        draw = ImageDraw.Draw(image)
        for y in range(HEIGHT):
            t = y / HEIGHT
            draw.line([(0, y), (WIDTH, y)],
                      fill=tuple(round(top[i] + (bottom[i] - top[i]) * t)
                                 for i in range(3)))
        overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        _draw_planisphere(ImageDraw.Draw(overlay))
        image.paste(overlay, (0, 0), overlay)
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
        image = _two_countries_background(background_variant)
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, WIDTH, 118], fill=(52, 18, 44))
        # En haut, juste les deux pins (les deux pays à différencier) :
        # ni libellé de format ni compteur ; le logo complet globe +
        # pins est en filigrane dans le fond (précision Jean-Guy).
        _draw_logo(image, WIDTH // 2 - 52, 8, size=52)
        draw = ImageDraw.Draw(image)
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
    # Colonnes larges et hautes : la zone photos occupe la hauteur
    # utile, plus de grande zone basse vide (retour Jean-Guy).
    return [(36, 440, 528, 1345), (552, 440, WIDTH - 36, 1345)]


def _draw_category_header(draw, tip: Tip, category: int, accent) -> None:
    row = tip.recap_table[category]
    label = f"TIP {category + 1} · {row.category.upper()}"
    font = _font(54)
    width = draw.textlength(label, font=font) + 96
    x0 = (WIDTH - width) / 2
    draw.rounded_rectangle([x0, 262, x0 + width, 344], radius=41,
                           fill=(255, 205, 40))
    draw.text((WIDTH // 2, 305), label, font=font, fill=(30, 22, 8),
              anchor="mm")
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


def _sticker(source: Image.Image, size=(416, 500), angle=-3.0,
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
        # Panneau légèrement translucide : le planisphère du fond reste
        # perceptible derrière les colonnes sans nuire aux photos.
        panel = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        panel_draw = ImageDraw.Draw(panel)
        panel_draw.rounded_rectangle(
            box, radius=36,
            fill=tuple(max(0, c - 18) for c in
                       FORMAT_COLORS[tip.format]) + (216,),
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
        font = _font(64)
        chip_w = draw.textlength(value, font=font) + 80
        draw.rounded_rectangle([cx - chip_w / 2, 1172, cx + chip_w / 2, 1272],
                               radius=50, fill=(255, 205, 40)
                               if is_current else (255, 255, 255))
        draw.text((cx, 1224), value, font=font, fill=(30, 22, 8),
                  anchor="mm")
    return image


def _draw_recap_table(image, tip: Tip, cache_dir: Path,
                      filled: int | None = None,
                      current: int | None = None):
    """Tableau récap complet dès le départ, ligne parlée surlignée.

    Une ligne par catégorie, une colonne par pays (drapeaux en en-tête).
    ``current`` = ligne dont la voix parle : fond jaune + contour fort ;
    les autres lignes restent entièrement visibles sur fond blanc.
    ``filled`` est conservé pour compatibilité mais ignoré : plus de
    remplissage progressif ni de « · · · » (retour Jean-Guy 2026-12-30).
    """
    draw = ImageDraw.Draw(image)
    accent = tuple(min(255, c + 90)
                   for c in FORMAT_COLORS.get(tip.format, (30, 30, 30)))
    x0, x1 = 48, WIDTH - 48
    cat_w = 300
    col_w = (x1 - x0 - cat_w) // 2
    header_h = 210
    row_h = 270 if len(tip.recap_table) <= 2 else 190
    y0 = 470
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
        draw.text((cx, y0 + 168), name,
                  font=_font(42 if len(name) <= 9 else 34),
                  fill=(255, 255, 255), anchor="mm")
    for i, row in enumerate(tip.recap_table):
        y = y0 + header_h + 14 + i * (row_h + 14)
        is_current = current is not None and i == current
        draw.rounded_rectangle(
            [x0, y, x1, y + row_h], radius=28,
            fill=(255, 205, 40) if is_current else (255, 255, 255),
            outline=(255, 255, 255) if is_current else accent,
            width=8 if is_current else 4)
        _draw_wrapped(draw, row.category, _font(46), x0 + 28, y + 40,
                      cat_w - 48, (30, 22, 8))
        for col in range(2):
            cx = x0 + cat_w + col * col_w + col_w // 2
            draw.text((cx, y + row_h // 2), row.values[col],
                      font=_font(68), fill=(30, 22, 8), anchor="mm")
    return image

def render_scene_frame(tip: Tip, scene: Scene, index: int, total: int,
                       cache_dir: Path, subtitle_text: str | None = None,
                       voiced: bool = False,
                       roulette_progress: float = 1.0,
                       pop_progress: float = 1.0,
                       background_variant: str = DEFAULT_BACKGROUND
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
        if two:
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
                       background_variant: str = DEFAULT_BACKGROUND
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
                          current=recap_step)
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
            steps = max(15, min(90, round(durations[i - 1] * ROULETTE_FPS)))
            total_units = max(steps, round(durations[i - 1] * 30))
            base_units, extra = divmod(total_units, steps)
            elapsed = 0.0
            for step in range(steps):
                units = base_units + (1 if step < extra else 0)
                step_duration = units / 30
                elapsed += step_duration
                path = out_dir / f"frame_{i:02d}_{scene.visual}_{step:02d}.png"
                render_scene_frame(
                    tip, scene, i, total, cache_dir,
                    subtitle_text=subtitle, voiced=voiced,
                    roulette_progress=min(
                        1.0, elapsed / ROULETTE_SPIN_SECONDS)).save(path)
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
