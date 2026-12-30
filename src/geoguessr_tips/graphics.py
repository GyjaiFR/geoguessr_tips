"""Visuels graphiques générés avec Pillow, drapeaux officiels en cache.

Ces visuels remplacent les photos quand aucune image libre vérifiée
n'existe (panneaux SALIDA/SAÍDA, enseigne avec numéro de téléphone) ou
quand un schéma est plus lisible qu'une photo (carte annotée, comparaison
de plaques). Assets tiers, tous sourcés dans data/common/ avec licence
commerciale : le fond de carte de France domaine public et les drapeaux
officiels de la collection flag-icons (MIT, SVG 4:3 téléchargés
explicitement dans cache/flags/, rasterisés via ffmpeg/librsvg ; repli
sur les motifs dessinés en code si le cache est absent).

Chaque fonction retourne une image RGB de la taille demandée (la zone
image d'une frame, 936x750 par défaut), dessinée en sur-échantillonnage
x2 puis réduite pour des contours nets.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import urllib.request
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .models import Tip, load_common_json

# Visuels toujours rendus en graphique original (pas de photo attendue).
FORCED_GRAPHIC_VISUALS = {
    "flag_roulette",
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

def _highway_sign(size, word: str,
                  highlight_accent: bool = False) -> Image.Image:
    # Pas de petit texte (pays/légende) sur la carte : l'en-tête de
    # catégorie et les colonnes pays de la vidéo le disent déjà
    # (retour Jean-Guy 2026-12-30).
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
    # Mot, lettre par lettre pour pouvoir surligner le Í
    font = _font(158)
    widths = [draw.textlength(ch, font=font) / _SS for ch in word]
    total = sum(widths)
    x = (width - total) / 2
    accent_box = None
    for ch, ch_width in zip(word, widths):
        fill = (255, 205, 40) if (highlight_accent and ch == "Í") else (255, 255, 255)
        draw.text((_s(x), _s(255)), ch, font=font, fill=fill, anchor="lm")
        if highlight_accent and ch == "Í":
            accent_box = (x - 14, 133, x + ch_width + 14, 247)
        x += ch_width
    if accent_box is not None:
        draw.ellipse(_box(accent_box), outline=(255, 205, 40), width=_s(9))
        # Petit zoom de l'accent, en pastille
        cx, cy, r = width - 150, 560, 74
        draw.ellipse(_box([cx - r, cy - r, cx + r, cy + r]),
                     fill=(8, 74, 166), outline=(255, 205, 40), width=_s(8))
        draw.text((_s(cx), _s(cy + 6)), "Í", font=_font(92),
                  fill=(255, 205, 40), anchor="mm")
        draw.line([_s(accent_box[2]), _s(205), _s(cx - r + 18), _s(cy - r + 26)],
                  fill=(255, 205, 40), width=_s(7))
    # Flèche de sortie, dans le panneau sous le mot
    ax, ay = width / 2, 392
    arrow = [(ax - 104, ay - 20), (ax + 34, ay - 20), (ax + 34, ay - 48),
             (ax + 128, ay), (ax + 34, ay + 48), (ax + 34, ay + 20),
             (ax - 104, ay + 20)]
    draw.polygon([(_s(x), _s(y)) for x, y in arrow], fill=(255, 255, 255))
    return _finish(image, size)


def salida_sign(size=(936, 750)) -> Image.Image:
    return _highway_sign(size, "SALIDA")


def saida_sign(size=(936, 750)) -> Image.Image:
    return _highway_sign(size, "SAÍDA", highlight_accent=True)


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
# Roulette drapeaux : ouverture du format « différencier deux pays »
#
# Les drapeaux défilent vite dans deux colonnes (gauche/droite), décélèrent
# et s'arrêtent sur les deux pays du tip, avec un « VS » central et les noms
# des pays. Drapeaux 100 % dessinés en code, simplifiés (bandes, croix,
# cercles) : reconnaissables au défilement, les deux pays du tip un peu plus
# soignés (blason espagnol schématique, sphère portugaise). Aucun asset tiers.
# Le rendu appelle flag_roulette() avec un progress 0..1 par sous-frame ;
# progress=1 donne l'image finale arrêtée.
# ---------------------------------------------------------------------------

# Données partagées par tous les formats, source unique dans
# data/common/ (sous-dossiers par nature) : noms de pays dans
# countries/countries.json, motifs de drapeaux et ordre de défilement
# de la roulette dans flags/flags.json. Rien en double dans le code.
@lru_cache(maxsize=1)
def _country_names() -> dict:
    return dict(load_common_json("countries/countries.json")["names"])


# Collection de drapeaux officiels : flag-icons (lipis), version épinglée,
# SVG 4:3 par code ISO, licence MIT (Copyright (c) 2013 Panayiotis
# Lipiridis, vérifiée sur https://github.com/lipis/flag-icons le
# 2026-12-30 ; crédit dans la description via models.FLAG_CREDIT).
# Métadonnées complètes dans data/common/flags/. Les SVG vivent dans
# cache/flags/ (jamais commités), téléchargés uniquement sur demande
# explicite (--download-flags), comme les images et les voix.
FLAG_ICONS_VERSION = "7.10.0"
FLAG_ICONS_BASE_URL = (
    f"https://cdn.jsdelivr.net/gh/lipis/flag-icons@{FLAG_ICONS_VERSION}")


def flag_cache_dir(cache_dir: Path) -> Path:
    return Path(cache_dir) / "flags" / f"flag-icons-{FLAG_ICONS_VERSION}"


def roulette_pool() -> list[str]:
    return list(load_common_json("flags/flags.json")["roulette_pool"])


def download_flags(cache_dir: Path, codes) -> list[Path]:
    """Télécharge explicitement les SVG flag-icons des codes demandés.

    À n'appeler que sur demande explicite de l'utilisateur (flag CLI).
    Télécharge aussi le fichier LICENSE MIT à côté des SVG.
    """
    dest_dir = flag_cache_dir(cache_dir) / "4x3"
    dest_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    wanted = sorted({str(c).lower() for c in codes})
    for code in wanted:
        dest = dest_dir / f"{code}.svg"
        if not dest.is_file():
            url = f"{FLAG_ICONS_BASE_URL}/flags/4x3/{code}.svg"
            request = urllib.request.Request(
                url, headers={"User-Agent": "geoguessr-tips/0.1 (flags)"})
            with urllib.request.urlopen(request, timeout=60) as response:
                content = response.read()
            if b"<svg" not in content[:512]:
                raise RuntimeError(f"SVG flag-icons invalide pour {code}")
            dest.write_bytes(content)
        downloaded.append(dest)
    licence = flag_cache_dir(cache_dir) / "LICENSE"
    if not licence.is_file():
        request = urllib.request.Request(
            f"{FLAG_ICONS_BASE_URL}/LICENSE",
            headers={"User-Agent": "geoguessr-tips/0.1 (flags)"})
        with urllib.request.urlopen(request, timeout=60) as response:
            licence.write_bytes(response.read())
    return downloaded


def country_name(code: str) -> str:
    return _country_names().get(code, code)


@lru_cache(maxsize=1)
def _flag_patterns() -> dict:
    raw = load_common_json("flags/flags.json")["patterns"]
    return {code: (spec["kind"], [tuple(c) for c in spec["colors"]])
            for code, spec in raw.items()}


def _roulette_pool() -> list:
    return roulette_pool()


@lru_cache(maxsize=128)
def _drawn_flag_image(code: str, width: int, height: int) -> Image.Image:
    """Repli : drapeau simplifié dessiné en code, coins arrondis."""
    w, h = width * _SS, height * _SS
    kind, colors = _flag_patterns().get(code, ("unknown", [(70, 70, 90)]))
    flag = Image.new("RGB", (w, h), colors[0])
    draw = ImageDraw.Draw(flag)
    if kind == "h":
        band = h / len(colors)
        for i, color in enumerate(colors):
            draw.rectangle([0, i * band, w, (i + 1) * band + 1], fill=color)
    elif kind == "v":
        band = w / len(colors)
        for i, color in enumerate(colors):
            draw.rectangle([i * band, 0, (i + 1) * band + 1, h], fill=color)
        if code == "CA":  # feuille schématique
            cx, cy, r = w // 2, h // 2, h // 5
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 0, 0))
    elif kind == "nordic":
        bg, cross = colors
        draw.rectangle([0, 0, w, h], fill=bg)
        arm = h * 0.16
        draw.rectangle([w * 0.30 - arm / 2, 0, w * 0.30 + arm / 2, h],
                       fill=cross)
        draw.rectangle([0, h / 2 - arm / 2, w, h / 2 + arm / 2], fill=cross)
        if code == "NO":  # liseré blanc autour de la croix bleue
            draw.rectangle([w * 0.30 - arm * 0.28, 0,
                            w * 0.30 + arm * 0.28, h], fill=cross)
            draw.rectangle([0, h / 2 - arm * 0.28, w, h / 2 + arm * 0.28],
                           fill=cross)
    elif kind == "circle":
        bg, disc = colors
        draw.rectangle([0, 0, w, h], fill=bg)
        r = h * 0.30
        draw.ellipse([w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r], fill=disc)
    elif kind == "triangle_h":
        top, bottom, triangle = colors
        draw.rectangle([0, 0, w, h / 2], fill=top)
        draw.rectangle([0, h / 2, w, h], fill=bottom)
        draw.polygon([(0, 0), (w * 0.42, h / 2), (0, h)], fill=triangle)
    elif kind == "canton_stripes":
        main, alt = colors
        stripes = 9 if code == "GR" else 7
        band = h / stripes
        for i in range(stripes):
            draw.rectangle([0, i * band, w, (i + 1) * band + 1],
                           fill=main if i % 2 == 0 else alt)
        canton_w, canton_h = w * 0.40, band * 5
        draw.rectangle([0, 0, canton_w, canton_h],
                       fill=(13, 94, 175) if code == "GR" else (60, 59, 110))
        if code == "GR":  # croix blanche du canton
            arm = canton_h * 0.18
            draw.rectangle([canton_w / 2 - arm / 2, 0,
                            canton_w / 2 + arm / 2, canton_h], fill=alt)
            draw.rectangle([0, canton_h / 2 - arm / 2, canton_w,
                            canton_h / 2 + arm / 2], fill=alt)
    elif kind == "swiss":
        bg, cross = colors
        draw.rectangle([0, 0, w, h], fill=bg)
        arm, length = h * 0.18, h * 0.62
        draw.rectangle([w / 2 - arm / 2, h / 2 - length / 2,
                        w / 2 + arm / 2, h / 2 + length / 2], fill=cross)
        draw.rectangle([w / 2 - length / 2, h / 2 - arm / 2,
                        w / 2 + length / 2, h / 2 + arm / 2], fill=cross)
    elif kind == "union":
        blue, white, red = colors
        draw.rectangle([0, 0, w, h], fill=blue)
        for x0, y0, x1, y1 in [(0, 0, w, h), (0, h, w, 0)]:
            draw.line([x0, y0, x1, y1], fill=white, width=int(h * 0.20))
            draw.line([x0, y0, x1, y1], fill=red, width=int(h * 0.07))
        draw.rectangle([w / 2 - h * 0.17, 0, w / 2 + h * 0.17, h], fill=white)
        draw.rectangle([0, h / 2 - h * 0.17, w, h / 2 + h * 0.17], fill=white)
        draw.rectangle([w / 2 - h * 0.10, 0, w / 2 + h * 0.10, h], fill=red)
        draw.rectangle([0, h / 2 - h * 0.10, w, h / 2 + h * 0.10], fill=red)
    elif kind == "spain":
        red, yellow = colors
        draw.rectangle([0, 0, w, h], fill=yellow)
        draw.rectangle([0, 0, w, h * 0.25], fill=red)
        draw.rectangle([0, h * 0.75, w, h], fill=red)
        # Blason schématique côté guindant
        sx, sy, sw, sh = w * 0.30, h * 0.34, w * 0.13, h * 0.32
        draw.rounded_rectangle([sx, sy, sx + sw, sy + sh],
                               radius=int(h * 0.04), fill=red,
                               outline=(255, 255, 255),
                               width=max(2, int(h * 0.02)))
        draw.rectangle([sx + sw * 0.18, sy + sh * 0.16,
                        sx + sw * 0.82, sy + sh * 0.42], fill=yellow)
    elif kind == "portugal":
        green, red = colors
        draw.rectangle([0, 0, w * 0.40, h], fill=green)
        draw.rectangle([w * 0.40, 0, w, h], fill=red)
        cx, cy, r = w * 0.40, h / 2, h * 0.30
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 223, 0),
                     outline=(180, 140, 0), width=max(2, int(h * 0.02)))
        r2 = r * 0.55
        draw.rounded_rectangle([cx - r2 * 0.8, cy - r2, cx + r2 * 0.8, cy + r2],
                               radius=int(r2 * 0.4), fill=red,
                               outline=(255, 255, 255),
                               width=max(2, int(h * 0.02)))
    else:  # code inconnu : fond neutre + code pays
        draw.text((w / 2, h / 2), code, font=_font(64),
                  fill=(255, 255, 255), anchor="mm")
    # Coins arrondis + fin contour
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, w - 1, h - 1], radius=int(h * 0.09), fill=255)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(flag, (0, 0), mask)
    return out


def _round_flag(flag: Image.Image) -> Image.Image:
    """Coins arrondis, sans contour/cadre autour du drapeau."""
    w, h = flag.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, w - 1, h - 1], radius=int(h * 0.09), fill=255)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(flag.convert("RGBA"), (0, 0), mask)
    return out


def _official_flag_image(code: str, width: int, height: int,
                         cache_dir: Path | None) -> Image.Image | None:
    """Drapeau officiel flag-icons rasterisé, ou None si absent du cache.

    Rasterisation ffmpeg (décodeur librsvg) vers un PNG de cache à la
    taille sur-échantillonnée demandée ; aucun téléchargement ici.
    """
    if cache_dir is None:
        return None
    svg = flag_cache_dir(cache_dir) / "4x3" / f"{code.lower()}.svg"
    if not svg.is_file():
        return None
    w, h = width * _SS, height * _SS
    # flag-icons est en 4:3, mais ffmpeg/librsvg rend le SVG (sans
    # width/height) dans un canevas carré 100x100 : le drapeau y est
    # letterboxé avec bandes transparentes, devenues noires après
    # conversion RGB, d'où des drapeaux écrasés. On rasterise donc en
    # grand, on recadre sur le contenu opaque (ratio 4:3 du viewBox),
    # puis on redimensionne sans déformation. Suffixe v3 : invalide les
    # anciens PNG de cache avec bandes.
    png = (flag_cache_dir(cache_dir) / "png"
           / f"{code.lower()}-1280-v3.png")
    if not png.is_file():
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            return None
        png.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(svg),
             "-vf", "scale=1280:1280:flags=lanczos,format=rgba",
             "-frames:v", "1", str(png)],
            capture_output=True, text=True)
        if result.returncode != 0 or not png.is_file():
            return None
    try:
        with Image.open(png) as image:
            flag = image.convert("RGBA")
    except Exception:
        return None
    bbox = flag.getchannel("A").getbbox()
    if bbox is not None:
        flag = flag.crop(bbox)  # retire le letterbox du canevas carré
    # Le contenu recadré est en 4:3 ; redimensionner vers le format
    # demandé (4:3 dans tous les usages) ne déforme donc pas. Si un
    # format non 4:3 était demandé, recadrage centré plutôt qu'écrasement.
    scale = max(w / flag.width, h / flag.height)
    resized = flag.resize(
        (max(w, round(flag.width * scale)),
         max(h, round(flag.height * scale))), Image.LANCZOS)
    left, top = (resized.width - w) // 2, (resized.height - h) // 2
    flag = resized.crop((left, top, left + w, top + h))
    return _round_flag(flag)


@lru_cache(maxsize=256)
def _flag_image(code: str, width: int, height: int,
                cache_dir: str | None = None) -> Image.Image:
    """Drapeau officiel flag-icons si en cache, sinon motif dessiné."""
    official = _official_flag_image(
        code, width, height, Path(cache_dir) if cache_dir else None)
    if official is not None:
        return official
    return _drawn_flag_image(code, width, height)


def flag_image(code: str, width: int, height: int,
               cache_dir: Path | None = None) -> Image.Image:
    """Drapeau (officiel si téléchargé) à la taille exacte demandée.

    Contrairement à ``_flag_image`` (sur-échantillonné ×2 pour la
    roulette), retourne une image ``width`` × ``height``.
    """
    return _flag_image(code, width, height,
                       str(cache_dir) if cache_dir else None).resize(
                           (width, height), Image.LANCZOS)


def _roulette_sequence(target: str, seed_offset: int) -> list[str]:
    pool = [c for c in _roulette_pool() if c != target]
    start = seed_offset % len(pool)
    rotated = pool[start:] + pool[:start]
    # Un drapeau après la cible : à l'arrêt, précédent / choisi /
    # suivant sont visibles, le choisi au centre (retour Jean-Guy
    # 2026-12-30 — sinon rien en dessous du drapeau choisi).
    following = rotated[13] if len(rotated) > 13 else rotated[0]
    return rotated[:13] + [target, following]


def flag_roulette(size=(936, 750), left: str = "ES", right: str = "PT",
                  progress: float = 1.0,
                  cache_dir: Path | None = None) -> Image.Image:
    """Une image de la roulette à l'avancement ``progress`` (0..1).

    Défilement rapide puis décélération (ease-out cubique) sur ~80 % de la
    durée, arrêt sur les deux pays, apparition du « VS » et des noms.
    """
    width, height = size
    progress = min(1.0, max(0.0, progress))
    # Fond transparent : les drapeaux défilent directement sur le fond
    # de la frame, sans panneau/cage derrière eux.
    image = Image.new("RGBA", (width * _SS, height * _SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # Juste les drapeaux qui défilent : pas de cage, cadre, bordure,
    # repères ni ampoules autour (retour Jean-Guy 2026-12-30).
    # Proportions flag-icons 4:3 respectées (272x204), taille choisie
    # pour trois drapeaux entiers visibles à l'arrêt : précédent,
    # choisi au centre, suivant en dessous.
    flag_w, flag_h, pitch = 272, 204, 224
    center_y = 330
    windows = [(36, 0, 428, 662), (508, 0, 900, 662)]
    spin = min(1.0, progress / 0.80)
    eased = 1 - (1 - spin) ** 3  # rapide au début, décélère, s'arrête net
    # Mise en avant du drapeau choisi une fois arrêté (retour Jean-Guy
    # 2026-12-30) : il grandit avec une bordure de surbrillance, le
    # précédent et le suivant passent en retrait (plus petits, estompés)
    # pour que l'œil lise sans ambiguïté quel drapeau est retenu.
    highlight = min(1.0, max(0.0, (progress - 0.80) / 0.12))
    highlight = 1 - (1 - highlight) ** 2
    sequences = [_roulette_sequence(left, 0), _roulette_sequence(right, 7)]
    for (x0, y0, x1, y1), sequence in zip(windows, sequences):
        # La cible est l'avant-dernier de la séquence (le dernier est
        # le suivant, visible sous le choisi à l'arrêt).
        target_index = len(sequence) - 2
        travel = target_index * pitch
        offset = travel * eased
        center_x = (x0 + x1) // 2
        for index, code in enumerate(sequence):
            flag_center_y = center_y + index * pitch - offset
            if flag_center_y + flag_h < y0 or flag_center_y - flag_h > y1:
                continue
            if index == target_index:
                scale = 1.0 + 0.24 * highlight
                alpha = 255
            elif abs(index - target_index) == 1:
                scale = 1.0 - 0.20 * highlight
                alpha = round(255 - 125 * highlight)
                # Écarter légèrement les voisins du centre agrandi.
                flag_center_y += (26 if index > target_index else -26) \
                    * highlight
            else:
                scale, alpha = 1.0, 255
            w, h = round(flag_w * scale), round(flag_h * scale)
            flag = _flag_image(code, w, h,
                               str(cache_dir) if cache_dir else None)
            if alpha < 255:
                flag = flag.copy()
                flag.putalpha(alpha)
            flag_x, flag_y = center_x - w // 2, flag_center_y - h // 2
            if spin < 0.55:  # traînée de vitesse pendant le défilement
                ghost = flag.copy()
                ghost.putalpha(70)
                for dy in (-26, 26):
                    image.paste(ghost, (_s(flag_x), _s(flag_y + dy)), ghost)
            image.paste(flag, (_s(flag_x), _s(flag_y)), flag)
            if index == target_index and highlight > 0:
                draw = ImageDraw.Draw(image)
                pad = 7
                draw.rounded_rectangle(
                    _box([flag_x - pad, flag_y - pad,
                          flag_x + w + pad, flag_y + h + pad]),
                    radius=_s(30), outline=(255, 205, 40,
                                            round(255 * highlight)),
                    width=_s(9))
        # Masquer seulement ce qui dépasse verticalement de la zone de
        # défilement, avec le fond uni : aucun cadre visible.
        draw = ImageDraw.Draw(image)
        draw.rectangle(_box([x0 - 8, 0, x1 + 8, y0]), fill=(0, 0, 0, 0))
        draw.rectangle(_box([x0 - 8, y1, x1 + 8, height]),
                       fill=(0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # VS central : apparaît en grossissant une fois la roulette arrêtée
    if progress > 0.78:
        pop = min(1.0, (progress - 0.78) / 0.14)
        pop = 1 - (1 - pop) ** 2
        radius = 78 * pop
        cx, cy = width / 2, center_y
        draw.ellipse(_box([cx - radius, cy - radius, cx + radius, cy + radius]),
                     fill=(255, 205, 40))
        if pop > 0.45:
            draw.text((_s(cx), _s(cy + 4)), "VS", font=_font(int(72 * pop)),
                      fill=(30, 22, 8), anchor="mm")
    # Nom du pays en pastille collée au bas du drapeau central choisi :
    # sans ambiguïté avec le drapeau suivant visible en dessous
    # (retour Jean-Guy 2026-12-30 — l'œil lisait le nom sous le
    # mauvais drapeau).
    if progress > 0.86:
        for (x0, _y0, x1, _y1), code in zip(windows, (left, right)):
            name = _country_names().get(code, code).upper()
            font = _font(46 if len(name) <= 9 else 38)
            cx = (x0 + x1) / 2
            pill_w = draw.textlength(name, font=font) / _SS + 64
            pill_y = center_y + flag_h * 1.24 / 2 - 6
            draw.rounded_rectangle(
                _box([cx - pill_w / 2, pill_y, cx + pill_w / 2,
                      pill_y + 62]),
                radius=_s(31), fill=(255, 205, 40))
            draw.text((_s(cx), _s(pill_y + 33)), name, font=font,
                      fill=(30, 22, 8), anchor="mm")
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
                 cache_dir: Path | None = None,
                 progress: float = 1.0) -> Image.Image | None:
    """Retourne le visuel graphique original d'une scène, ou None.

    ``progress`` ne sert qu'à la roulette drapeaux (avancement 0..1 de
    l'animation ; 1 = arrêtée sur les deux pays du tip).
    """
    if visual == "flag_roulette":
        countries = list(tip.countries) if tip is not None else []
        left = countries[0] if countries else "ES"
        right = countries[1] if len(countries) > 1 else "PT"
        return flag_roulette(size, left, right, progress, cache_dir)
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
