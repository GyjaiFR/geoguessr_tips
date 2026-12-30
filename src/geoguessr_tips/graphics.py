"""Visuels graphiques 100 % originaux, générés avec Pillow.

Ces visuels remplacent les photos quand aucune image libre vérifiée
n'existe (panneaux SALIDA/SAÍDA, enseigne avec numéro de téléphone) ou
quand un schéma est plus lisible qu'une photo (carte annotée, comparaison
de plaques). Aucun asset tiers, à une exception près : le fond de carte de
France domaine public déjà sourcé dans ``data/tips.json``, utilisé quand il
est présent dans le cache local (téléchargement explicite uniquement).
Sans ce fichier, une carte schématique originale simplifiée est dessinée.

Chaque fonction retourne une image RGB de la taille demandée (la zone
image d'une frame, 936x750 par défaut), dessinée en sur-échantillonnage
x2 puis réduite pour des contours nets.
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .models import Tip

# Visuels toujours rendus en graphique original (pas de photo attendue).
FORCED_GRAPHIC_VISUALS = {
    "sign_salida",
    "sign_saida",
    "shop_sign_phone_number",
    "france_map_01_02_03",
    "france_map_04_05",
    "france_map",
    "comparison_card",
}
# Visuels graphiques de secours : utilisés seulement si aucune photo
# sourcée n'est dans le cache local (la photo reste prioritaire).
FALLBACK_GRAPHIC_VISUALS = {
    "split_locations",
    "street_sign_calle",
    "street_sign_rua",
}
GRAPHIC_VISUALS = FORCED_GRAPHIC_VISUALS | FALLBACK_GRAPHIC_VISUALS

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

_SS = 2  # facteur de sur-échantillonnage


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    for candidate in _FONT_CANDIDATES if bold else _FONT_REGULAR_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size * _SS)
    return ImageFont.load_default()  # type: ignore[return-value]


def _canvas(size: tuple[int, int], color) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (size[0] * _SS, size[1] * _SS), color)
    return image, ImageDraw.Draw(image)


def _finish(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    return image.resize(size, Image.LANCZOS)


def _s(value: float) -> int:
    return round(value * _SS)


def _box(box) -> list[int]:
    return [_s(v) for v in box]


# ---------------------------------------------------------------------------
# Panneaux d'autoroute SALIDA / SAÍDA
# ---------------------------------------------------------------------------

def _highway_sign(size, word: str, country: str, caption: str,
                  highlight_accent: bool = False) -> Image.Image:
    width, height = size
    image, draw = _canvas(size, (168, 205, 232))  # ciel
    # Sol / route
    draw.rectangle(_box([0, height - 120, width, height]), fill=(74, 78, 84))
    draw.rectangle(_box([0, height - 120, width, height - 104]),
                   fill=(240, 240, 240))
    for x in range(30, width, 150):
        draw.rectangle(_box([x, height - 62, x + 80, height - 48]),
                       fill=(250, 250, 250))
    # Poteaux
    for x in (width * 0.22, width * 0.78):
        draw.rectangle(_box([x - 13, 330, x + 13, height - 110]),
                       fill=(110, 116, 122))
    # Panneau bleu
    panel = [58, 92, width - 58, 470]
    draw.rounded_rectangle(_box(panel), radius=_s(42), fill=(8, 74, 166),
                           outline=(255, 255, 255), width=_s(12))
    draw.text((_s(width / 2), _s(152)), country, font=_font(44),
              fill=(190, 220, 255), anchor="mm")
    # Mot, lettre par lettre pour pouvoir surligner le Í
    font = _font(158)
    widths = [draw.textlength(ch, font=font) / _SS for ch in word]
    total = sum(widths)
    x = (width - total) / 2
    accent_box = None
    for ch, ch_width in zip(word, widths):
        fill = (255, 205, 40) if (highlight_accent and ch == "Í") else (255, 255, 255)
        draw.text((_s(x), _s(300)), ch, font=font, fill=fill, anchor="lm")
        if highlight_accent and ch == "Í":
            accent_box = (x - 14, 178, x + ch_width + 14, 292)
        x += ch_width
    if accent_box is not None:
        draw.ellipse(_box(accent_box), outline=(255, 205, 40), width=_s(9))
        # Petit zoom de l'accent, en pastille
        cx, cy, r = width - 150, 560, 74
        draw.ellipse(_box([cx - r, cy - r, cx + r, cy + r]),
                     fill=(8, 74, 166), outline=(255, 205, 40), width=_s(8))
        draw.text((_s(cx), _s(cy + 6)), "Í", font=_font(92),
                  fill=(255, 205, 40), anchor="mm")
        draw.line([_s(accent_box[2]), _s(250), _s(cx - r + 18), _s(cy - r + 26)],
                  fill=(255, 205, 40), width=_s(7))
    # Flèche de sortie, dans le panneau sous le mot
    ax, ay = width / 2, 414
    arrow = [(ax - 104, ay - 20), (ax + 34, ay - 20), (ax + 34, ay - 48),
             (ax + 128, ay), (ax + 34, ay + 48), (ax + 34, ay + 20),
             (ax - 104, ay + 20)]
    draw.polygon([(_s(x), _s(y)) for x, y in arrow], fill=(255, 255, 255))
    # Légende à gauche, pour ne pas passer sous la pastille zoom du Í
    draw.text((_s(58), _s(556)), caption, font=_font(40),
              fill=(20, 52, 96), anchor="lm")
    return _finish(image, size)


def salida_sign(size=(936, 750)) -> Image.Image:
    return _highway_sign(size, "SALIDA", "ESPAÑA",
                         "Spanish: no accent on the I")


def saida_sign(size=(936, 750)) -> Image.Image:
    return _highway_sign(size, "SAÍDA", "PORTUGAL",
                         "Portuguese: accent on the Í!",
                         highlight_accent=True)


# ---------------------------------------------------------------------------
# Plaques de rue CALLE / RUA (secours si pas de photo en cache)
# ---------------------------------------------------------------------------

def _street_plaque(size, line1: str, line2: str, caption: str) -> Image.Image:
    width, height = size
    image, draw = _canvas(size, (196, 170, 140))  # mur
    for y in range(0, height, 92):  # joints de pierre
        draw.line([0, _s(y), _s(width), _s(y)], fill=(172, 146, 116),
                  width=_s(4))
    plaque = [88, 180, width - 88, 500]
    draw.rounded_rectangle(_box(plaque), radius=_s(26), fill=(250, 248, 240),
                           outline=(24, 62, 128), width=_s(14))
    draw.text((_s(width / 2), _s(292)), line1, font=_font(104),
              fill=(24, 62, 128), anchor="mm")
    draw.text((_s(width / 2), _s(418)), line2, font=_font(72),
              fill=(24, 62, 128), anchor="mm")
    draw.text((_s(width / 2), _s(600)), caption, font=_font(46),
              fill=(255, 255, 255), anchor="mm")
    return _finish(image, size)


def calle_plaque(size=(936, 750)) -> Image.Image:
    return _street_plaque(size, "CALLE", "DE LA LUZ", "“Calle” = street in Spanish")


def rua_plaque(size=(936, 750)) -> Image.Image:
    return _street_plaque(size, "RUA", "DA LUZ", "“Rua” = street in Portuguese")


def split_locations(size=(936, 750)) -> Image.Image:
    width, height = size
    image, draw = _canvas(size, (30, 30, 42))
    half = (width // 2, height)
    image.paste(calle_plaque(half), (0, 0))
    image.paste(rua_plaque(half), (_s(width // 2), 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle(_box([width / 2 - 6, 0, width / 2 + 6, height]),
                   fill=(255, 255, 255))
    cx, cy, r = width / 2, height / 2, 74
    draw.ellipse(_box([cx - r, cy - r, cx + r, cy + r]), fill=(255, 205, 40),
                 outline=(255, 255, 255), width=_s(8))
    draw.text((_s(cx), _s(cy + 4)), "VS", font=_font(64), fill=(30, 30, 30),
              anchor="mm")
    return _finish(image, size)


# ---------------------------------------------------------------------------
# Enseigne fictive française avec numéro 04 00 00 00 00
# ---------------------------------------------------------------------------

def shop_sign(size=(936, 750)) -> Image.Image:
    width, height = size
    image, draw = _canvas(size, (176, 208, 235))  # ciel
    # Façade
    draw.rectangle(_box([70, 60, width - 70, height - 40]), fill=(246, 234, 210))
    draw.rectangle(_box([70, 60, width - 70, height - 40]),
                   outline=(150, 120, 84), width=_s(6))
    # Bandeau enseigne (nom entièrement fictif)
    draw.rectangle(_box([70, 60, width - 70, 218]), fill=(24, 92, 62))
    draw.text((_s(width / 2), _s(122)), "Boulangerie du Soleil",
              font=_font(66), fill=(255, 244, 200), anchor="mm")
    draw.text((_s(width / 2), _s(184)), "pain  •  viennoiseries  •  pâtisserie",
              font=_font(34, bold=False), fill=(255, 255, 255), anchor="mm")
    # Auvent rayé
    stripe_w = 64
    for i, x in enumerate(range(70, width - 70, stripe_w)):
        color = (196, 48, 44) if i % 2 == 0 else (252, 250, 244)
        draw.polygon([(_s(x), _s(218)), (_s(min(x + stripe_w, width - 70)), _s(218)),
                      (_s(min(x + stripe_w, width - 70) + 18), _s(292)),
                      (_s(x - 18), _s(292))], fill=color)
    # Vitrine + pains schématiques
    draw.rounded_rectangle(_box([120, 330, 560, 560]), radius=_s(18),
                           fill=(214, 232, 240), outline=(110, 90, 64), width=_s(7))
    for cx, cy in [(210, 470), (330, 470), (450, 470)]:
        draw.ellipse(_box([cx - 78, cy - 38, cx + 78, cy + 38]),
                     fill=(222, 164, 84), outline=(170, 116, 48), width=_s(5))
        for dx in (-38, 0, 38):
            draw.line([_s(cx + dx - 14), _s(cy - 20), _s(cx + dx + 14), _s(cy + 20)],
                      fill=(170, 116, 48), width=_s(6))
    # Porte
    draw.rounded_rectangle(_box([640, 330, 816, 560]), radius=_s(18),
                           fill=(96, 140, 108), outline=(110, 90, 64), width=_s(7))
    draw.ellipse(_box([768, 432, 796, 460]), fill=(240, 210, 110))
    # Bandeau numéro, très lisible, 04 mis en évidence
    band = [70, 592, width - 70, 700]
    draw.rounded_rectangle(_box(band), radius=_s(24), fill=(255, 255, 255),
                           outline=(24, 92, 62), width=_s(8))
    font = _font(84)
    prefix, rest = "04", " 00 00 00 00"
    prefix_w = draw.textlength(prefix, font=font) / _SS
    rest_w = draw.textlength(rest, font=font) / _SS
    x = (width - prefix_w - rest_w) / 2
    draw.rounded_rectangle(_box([x - 18, 606, x + prefix_w + 18, 686]),
                           radius=_s(20), fill=(255, 205, 40))
    draw.text((_s(x), _s(648)), prefix, font=font, fill=(160, 40, 30),
              anchor="lm")
    draw.text((_s(x + prefix_w), _s(648)), rest, font=font,
              fill=(30, 30, 30), anchor="lm")
    draw.text((_s(width - 92), _s(height - 24)), "numéro fictif",
              font=_font(28, bold=False), fill=(70, 80, 90), anchor="rm")
    return _finish(image, size)


# ---------------------------------------------------------------------------
# Carte de France annotée 01-05
# ---------------------------------------------------------------------------

# Coordonnées dans le repère du SVG sourcé (507x520). Zones approximatives
# des indicatifs, découpées en polygones qui pavent le plan puis sont
# rognés par le contour de la France.
_SVG_W, _SVG_H = 507, 520
# Frontières partagées entre zones voisines : les polygones pavent le plan
# sans trou ni recouvrement (hors pastille 01 dessinée par-dessus).
_ZONE_POLYGONS = {
    "02": [(0, 0), (252, 0), (252, 150), (240, 235), (228, 288), (0, 288)],
    "03": [(252, 0), (507, 0), (507, 292), (405, 292), (350, 278),
           (300, 262), (240, 235), (252, 150)],
    "05": [(0, 288), (228, 288), (262, 330), (285, 390), (300, 520), (0, 520)],
    "04": [(228, 288), (240, 235), (300, 262), (350, 278), (405, 292),
           (507, 292), (507, 520), (300, 520), (285, 390), (262, 330)],
}
_ZONE_COLORS = {
    "01": (214, 48, 49),
    "02": (38, 132, 196),
    "03": (124, 82, 190),
    "04": (238, 140, 36),
    "05": (36, 164, 96),
}
_ZONE_LABELS = {  # code -> (position étiquette, nom)
    "01": ((265, 108), "Paris"),
    "02": ((128, 196), "Nord-Ouest"),
    "03": ((392, 142), "Nord-Est"),
    "04": ((392, 392), "Sud-Est"),
    "05": ((168, 398), "Sud-Ouest"),
}
_PARIS_CENTER = (265, 108)

# Contour schématique original (secours sans le SVG domaine public),
# dans le même repère 507x520.
_SCHEMATIC_OUTLINE = [
    (250, 10), (292, 28), (328, 58), (368, 52), (402, 92), (496, 114),
    (472, 188), (436, 214), (448, 268), (476, 320), (442, 380), (496, 396),
    (458, 450), (352, 446), (312, 430), (272, 496), (152, 472), (104, 440),
    (120, 322), (106, 252), (56, 192), (14, 142), (88, 126), (108, 80),
    (180, 96), (206, 70), (250, 44),
]


def _flatten_svg_path(d: str) -> list[tuple[float, float]]:
    """Aplatit un chemin SVG simple (M/L/C/Z, absolus) en polygone.

    Suffisant pour le fond de carte sourcé ; lève ValueError sur toute
    commande non gérée pour retomber proprement sur le schéma original.
    """
    tokens = re.findall(r"[A-Za-z]|-?\d*\.?\d+(?:e[-+]?\d+)?", d)
    points: list[tuple[float, float]] = []
    i = 0
    current = (0.0, 0.0)
    command = None

    def numbers(count: int) -> list[float]:
        nonlocal i
        if i + count > len(tokens) or any(
                re.fullmatch(r"[A-Za-z]", t) for t in tokens[i:i + count]):
            raise ValueError("chemin SVG tronqué")
        values = [float(tokens[i + k]) for k in range(count)]
        i += count
        return values

    while i < len(tokens):
        if re.fullmatch(r"[A-Za-z]", tokens[i]):
            command = tokens[i]
            i += 1
            if command in "Zz":
                break
            if command not in "MLC":
                raise ValueError(f"commande SVG non gérée : {command}")
            continue
        if command == "M":
            x, y = numbers(2)
            current = (x, y)
            points.append(current)
            command = "L"  # paires suivantes = lineto implicite
        elif command == "L":
            x, y = numbers(2)
            current = (x, y)
            points.append(current)
        elif command == "C":
            x1, y1, x2, y2, x3, y3 = numbers(6)
            x0, y0 = current
            for step in range(1, 17):
                t = step / 16
                mt = 1 - t
                points.append((
                    mt**3 * x0 + 3 * mt * mt * t * x1 + 3 * mt * t * t * x2 + t**3 * x3,
                    mt**3 * y0 + 3 * mt * mt * t * y1 + 3 * mt * t * t * y2 + t**3 * y3,
                ))
            current = (x3, y3)
        else:
            raise ValueError(f"chemin SVG illisible près de {tokens[i]!r}")
    if len(points) < 3:
        raise ValueError("chemin SVG trop court")
    return points


def _france_outline(svg_path: Path | None) -> list[tuple[float, float]]:
    """Contour de la France : SVG domaine public du cache, sinon schéma."""
    if svg_path is not None and svg_path.is_file():
        try:
            text = svg_path.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r'<path[^>]*\bd="([^"]*)"', text, re.S)
            if match:
                return _flatten_svg_path(match.group(1))
        except (OSError, ValueError):
            pass
    return [(float(x), float(y)) for x, y in _SCHEMATIC_OUTLINE]


def france_map(size=(936, 750), highlight: set[str] | None = None,
               svg_path: Path | None = None) -> Image.Image:
    """Carte annotée des indicatifs 01-05, zones citées mises en évidence."""
    width, height = size
    highlight = set(highlight or _ZONE_COLORS)
    image, draw = _canvas(size, (250, 248, 240))

    # Zone carte : hauteur pleine, centrée horizontalement.
    map_h = height - 36
    scale = map_h / _SVG_H
    map_w = _SVG_W * scale
    ox = (width - map_w) / 2
    oy = 18

    def pt(p):
        return (_s(ox + p[0] * scale), _s(oy + p[1] * scale))

    def poly(points):
        return [pt(p) for p in points]

    outline = _france_outline(svg_path)
    # Masque France en pleine résolution sur-échantillonnée.
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).polygon(poly(outline), fill=255)

    zones = Image.new("RGB", image.size, (250, 248, 240))
    zdraw = ImageDraw.Draw(zones)
    for code, polygon in _ZONE_POLYGONS.items():
        color = _ZONE_COLORS[code]
        if code not in highlight:
            color = tuple(int(c * 0.35 + 205 * 0.65) for c in color)
        zdraw.polygon(poly(polygon), fill=color)
    # 01 : pastille Île-de-France par-dessus 02/03.
    cx, cy = _PARIS_CENTER
    rx, ry = 40, 31
    color01 = _ZONE_COLORS["01"] if "01" in highlight else (232, 170, 170)
    zdraw.ellipse([pt((cx - rx, cy - ry)), pt((cx + rx, cy + ry))],
                  fill=color01, outline=(255, 255, 255), width=_s(4))
    image.paste(zones, (0, 0), mask)
    # Frontières de zones, rognées par le masque France.
    borders = Image.new("RGB", image.size, (250, 248, 240))
    bdraw = ImageDraw.Draw(borders)
    for polygon in _ZONE_POLYGONS.values():
        bdraw.line(poly(polygon) + [pt(polygon[0])], fill=(255, 255, 255),
                   width=_s(4))
    # Ne garder des frontières que l'intérieur du pays : on repart de
    # l'image courante et on ne colle que les pixels blancs des frontières.
    border_mask = borders.convert("L").point(lambda v: 255 if v > 250 else 0)
    image.paste((255, 255, 255), (0, 0),
                ImageChops.multiply(border_mask, mask))
    draw = ImageDraw.Draw(image)
    draw.line(poly(outline) + [pt(outline[0])], fill=(60, 60, 60), width=_s(5))

    # Étiquettes : code en pastille + nom de zone.
    for code, ((lx, ly), name) in _ZONE_LABELS.items():
        active = code in highlight
        chip_w, chip_h = (178, 96) if code != "01" else (118, 84)
        center = pt((lx, ly)) if code != "01" else pt((lx, ly - 60))
        box = [center[0] - _s(chip_w / 2), center[1] - _s(chip_h / 2),
               center[0] + _s(chip_w / 2), center[1] + _s(chip_h / 2)]
        if code == "01":
            paris = pt(_PARIS_CENTER)
            draw.line([center, paris], fill=(60, 60, 60), width=_s(5))
            draw.ellipse([paris[0] - _s(10), paris[1] - _s(10),
                          paris[0] + _s(10), paris[1] + _s(10)],
                         fill=(255, 255, 255), outline=(60, 60, 60), width=_s(4))
        draw.rounded_rectangle(
            box, radius=_s(20),
            fill=(255, 255, 255) if active else (238, 238, 238),
            outline=_ZONE_COLORS[code] if active else (170, 170, 170),
            width=_s(7 if active else 4),
        )
        text_color = (25, 25, 25) if active else (130, 130, 130)
        draw.text((center[0], center[1] - _s(18)), code, font=_font(44),
                  fill=text_color, anchor="mm")
        draw.text((center[0], center[1] + _s(26)), name,
                  font=_font(26, bold=False), fill=text_color, anchor="mm")
    return _finish(image, size)


# ---------------------------------------------------------------------------
# Comparaison plaques jaunes NL vs UK (bonus)
# ---------------------------------------------------------------------------

def _car_schematic(draw, box, plate_color, plate_text, rear: bool):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    body = (52, 96, 168) if not rear else (64, 108, 178)
    # Habitacle
    draw.polygon([(_s(x0 + w * 0.18), _s(y0 + h * 0.42)),
                  (_s(x0 + w * 0.32), _s(y0 + h * 0.08)),
                  (_s(x0 + w * 0.68), _s(y0 + h * 0.08)),
                  (_s(x0 + w * 0.82), _s(y0 + h * 0.42))],
                 fill=(170, 205, 235), outline=(30, 40, 60))
    # Carrosserie
    draw.rounded_rectangle(_box([x0, y0 + h * 0.38, x1, y0 + h * 0.88]),
                           radius=_s(34), fill=body, outline=(30, 40, 60),
                           width=_s(5))
    # Feux
    light = (220, 48, 44) if rear else (255, 240, 180)
    for lx in (x0 + w * 0.06, x1 - w * 0.06):
        draw.ellipse(_box([lx - 26, y0 + h * 0.48, lx + 26, y0 + h * 0.62]),
                     fill=light, outline=(30, 40, 60), width=_s(4))
    # Plaque
    plate = [x0 + w * 0.17, y0 + h * 0.58, x1 - w * 0.17, y0 + h * 0.80]
    draw.rounded_rectangle(_box(plate), radius=_s(12), fill=plate_color,
                           outline=(30, 30, 30), width=_s(5))
    draw.text((_s((plate[0] + plate[2]) / 2), _s((plate[1] + plate[3]) / 2)),
              plate_text, font=_font(36), fill=(20, 20, 20), anchor="mm")
    # Roues
    for wx in (x0 + w * 0.13, x1 - w * 0.13):
        draw.ellipse(_box([wx - 30, y1 - 52, wx + 30, y1 + 8]),
                     fill=(28, 28, 32), outline=(90, 90, 96), width=_s(5))


def yellow_plates_comparison(size=(936, 750)) -> Image.Image:
    width, height = size
    image, draw = _canvas(size, (244, 246, 248))
    yellow, white = (250, 205, 30), (252, 252, 252)
    columns = [
        ("NETHERLANDS", yellow, yellow, "yellow + yellow"),
        ("UK", white, yellow, "white + yellow"),
    ]
    col_w = width / 2
    for i, (name, front, rear, caption) in enumerate(columns):
        x0 = i * col_w
        if i:
            draw.line([_s(x0), _s(24), _s(x0), _s(height - 24)],
                      fill=(190, 196, 204), width=_s(5))
        draw.text((_s(x0 + col_w / 2), _s(58)), name, font=_font(48),
                  fill=(25, 25, 25), anchor="mm")
        for j, (label, color) in enumerate((("FRONT", front), ("BACK", rear))):
            top = 118 + j * 272
            draw.text((_s(x0 + 52), _s(top + 22)), label, font=_font(32),
                      fill=(110, 110, 110), anchor="lm")
            _car_schematic(draw, [x0 + 62, top + 48, x0 + col_w - 62, top + 252],
                           color, "AB-123-C" if i == 0 else "AB12 CDE",
                           rear=(j == 1))
        draw.rounded_rectangle(
            _box([x0 + 40, height - 92, x0 + col_w - 40, height - 28]),
            radius=_s(18), fill=(255, 205, 40))
        draw.text((_s(x0 + col_w / 2), _s(height - 60)), caption,
                  font=_font(38), fill=(25, 25, 25), anchor="mm")
    return _finish(image, size)


# ---------------------------------------------------------------------------
# Dispatch par identifiant de visuel de scène
# ---------------------------------------------------------------------------

def _cached_france_svg(tip: Tip | None, cache_dir: Path | None) -> Path | None:
    if tip is None or cache_dir is None:
        return None
    for image in tip.sourced_images:
        filename = str(image.get("file") or "")
        if filename.lower().endswith(".svg"):
            candidate = cache_dir / tip.id / filename
            if candidate.is_file():
                return candidate
    return None


def make_graphic(visual: str, size=(936, 750), tip: Tip | None = None,
                 cache_dir: Path | None = None) -> Image.Image | None:
    """Retourne le visuel graphique original d'une scène, ou None."""
    if visual == "sign_salida":
        return salida_sign(size)
    if visual == "sign_saida":
        return saida_sign(size)
    if visual == "shop_sign_phone_number":
        return shop_sign(size)
    if visual == "france_map_01_02_03":
        return france_map(size, {"01", "02", "03"},
                          _cached_france_svg(tip, cache_dir))
    if visual == "france_map_04_05":
        return france_map(size, {"04", "05"},
                          _cached_france_svg(tip, cache_dir))
    if visual == "france_map":
        return france_map(size, None, _cached_france_svg(tip, cache_dir))
    if visual == "comparison_card":
        # Schéma plaques jaunes uniquement pour l'exemple NL/UK.
        if tip is not None and not {"NL", "GB"} <= set(tip.countries):
            return None
        return yellow_plates_comparison(size)
    if visual == "split_locations":
        return split_locations(size)
    if visual == "street_sign_calle":
        return calle_plaque(size)
    if visual == "street_sign_rua":
        return rua_plaque(size)
    return None
