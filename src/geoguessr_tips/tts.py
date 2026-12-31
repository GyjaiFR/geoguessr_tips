"""Synthèse vocale locale (Kokoro anglais / Piper) et narration synchronisée.

Moteur par défaut depuis le casting du 2026-12-30 : **Kokoro-82M**
(hexgrad, poids et voix **Apache-2.0**), voix anglaise ``af_heart`` en
version lente (``speed`` 0,90, verrouillée le 2026-12-30 après casting
en trois tours et recalibration du vérificateur robot sur statistiques
de parole humaine). Mise en œuvre : modèle ONNX multi-langue
``kokoro-multi-lang-v1_0`` exécuté par sherpa-onnx (CPU, sans torch),
phonémisation espeak via ``piper_phonemize`` (repli : le phonémiseur
espeak-ng de piper-tts, même bibliothèque, si ``piper_phonemize`` n'est
pas installé — il n'est pas publié sur PyPI), phrases et clauses
synthétisées séparément avec pauses explicites **variées** aux
ponctuations (voir ``PausePolicy`` : durées déterministes tirées dans
les plages humaines, CV cible ≥ 0,30),
normalisation crête à −1 dB. Le modèle (~350 Mo) vit dans
``cache/tts/kokoro/`` (jamais commité) et n'est téléchargé que via
``--download-voices`` ; l'ancien cache de casting
``cache/casting/kokoro-multi-lang-v1_0/`` est reconnu s'il existe.
Attribution : Kokoro-82M par hexgrad (Apache-2.0) ; la voix française
``ff_siwis`` dérive du corpus SIWIS (CC BY 4.0, attribution requise) —
mais aucune voix française n'a été retenue au casting : le français
reste sur Piper pour l'instant, à recaster.

Piper reste disponible en option (``--engine piper``) et par défaut en
français.

Choix du moteur (vérifié le 2026-12-30, voir docs/architecture.md) :
Piper (OHF-Voice/piper1-gpl, GPL-3.0-or-later) tourne en local, sans compte
ni réseau une fois la voix téléchargée. La licence du moteur ne couvre pas
les voix : chaque voix Piper hérite des conditions de ses données
d'entraînement, y compris celles de la voix de base dont elle est dérivée.
On n'utilise donc par défaut que des voix figurant sur la liste
« commercial use » officielle du projet Piper (chaîne d'entraînement
entièrement compatible avec un usage commercial) :

- anglais : ``en_US-ljspeech-medium`` — dataset LJ Speech, domaine public,
  entraîné de zéro (aucune attribution requise, crédit donné par
  transparence) ;
- français : ``fr_FR-siwis-medium`` — dataset SIWIS (CC BY 4.0), dérivé de
  la base ``hifi_tts_92`` entraînée sur Hi-Fi TTS (NVIDIA, CC BY 4.0) :
  attribution des deux datasets requise, générée par ``attributions``.

Attention : les anciennes copies de ``fr_FR-siwis-medium`` dérivaient de la
voix lessac (licence de recherche non commerciale). Le téléchargement
récupère aussi le ``MODEL_CARD`` et refuse une copie dont la carte mentionne
lessac. Les modèles (~60 Mo par voix) vivent dans ``cache/tts/voices/``,
jamais dans le repo, et ne sont téléchargés que via ``--download-voices``.

``edge-tts`` a été écarté : aucun document Microsoft n'autorise
explicitement l'usage commercial de l'audio Edge Read Aloud dans des vidéos
monétisées.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import random
import statistics
import re
import tarfile
import urllib.request
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .models import Tip, load_common_json

PIPER_VOICES_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
_VOICE_PATTERN = re.compile(
    r"^(?P<family>[^-]+)_(?P<region>[^-]+)-(?P<name>[^-]+)-(?P<quality>.+)$"
)

# Pause de respiration après chaque segment parlé (scène, récap, CTA),
# utilisée quand la variation des pauses est désactivée.
DEFAULT_PAUSE_SECONDS = 0.35
KOKORO_PAUSE_SECONDS = 0.5
# Voix anglaise verrouillée le 2026-12-30 : af_heart speed 0,90
# (n°02 du casting tour 3, 98,5/100 au vérificateur recalibré sur
# statistiques de parole humaine ; les blends kore/sky dépassaient la
# variabilité F0 humaine et les deux voix très différentes essayées
# ensuite n'ont pas été aimées).
KOKORO_DEFAULT_SPEED = 0.90
KOKORO_PEAK = 0.89  # normalisation crête −1 dB, comme l'échantillon
KOKORO_MODEL_NAME = "kokoro-multi-lang-v1_0"
KOKORO_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
    "kokoro-multi-lang-v1_0.tar.bz2"
)
SENTENCE_SILENCE_SECONDS = 0.12
# Plafond de débit par clause (mots/min) : haut de la plage humaine
# expressive (155–190) avec marge pour les clauses courtes.
MAX_CLAUSE_WPM = 205
TIMELINE_SAMPLE_RATE = 44100


@dataclass(frozen=True)
class VoiceInfo:
    voice_id: str
    language: str
    licence: str
    credit: str
    model_card_url: str
    # Rythme par défaut : les voix Piper parlent vite, on pose un peu.
    length_scale: float = 1.0


VERIFIED_VOICES: dict[str, VoiceInfo] = {
    "en_US-ljspeech-medium": VoiceInfo(
        voice_id="en_US-ljspeech-medium",
        language="en",
        licence="domaine public (dataset LJ Speech)",
        credit=(
            "Voix de synthèse : Piper, voix en_US-ljspeech-medium entraînée "
            "sur le dataset LJ Speech (domaine public, "
            "https://keithito.com/LJ-Speech-Dataset/)."
        ),
        model_card_url=(
            "https://huggingface.co/rhasspy/piper-voices/blob/main/"
            "en/en_US/ljspeech/medium/MODEL_CARD"
        ),
        length_scale=1.05,
    ),
    "fr_FR-siwis-medium": VoiceInfo(
        voice_id="fr_FR-siwis-medium",
        language="fr",
        licence="CC BY 4.0 (SIWIS + base Hi-Fi TTS)",
        credit=(
            "Voix de synthèse : Piper, voix fr_FR-siwis-medium entraînée sur "
            "la SIWIS French Speech Synthesis Database (Yamagishi, Honnet, "
            "Garner, Lazaridis, University of Edinburgh, 2017, CC BY 4.0, "
            "https://datashare.is.ed.ac.uk/handle/10283/2353), dérivée de la "
            "base hifi_tts_92 entraînée sur le Hi-Fi Multi-Speaker English "
            "TTS Dataset (Bakhturina, Lavrukhin, Ginsburg, Zhang, NVIDIA, "
            "CC BY 4.0, https://www.openslr.org/109/, lectrice 92 : "
            "Cori Samuel)."
        ),
        model_card_url=(
            "https://huggingface.co/rhasspy/piper-voices/blob/main/"
            "fr/fr_FR/siwis/medium/MODEL_CARD"
        ),
        length_scale=1.15,
    ),
}

DEFAULT_VOICE_BY_LANGUAGE = {
    "en": "en_US-ljspeech-medium",
    "fr": "fr_FR-siwis-medium",
}

# --------------------------------------------------------------------------
# Kokoro-82M (Apache-2.0) via sherpa-onnx. sid = identifiant locuteur dans
# le modèle kokoro-multi-lang-v1_0, vérifié au casting du 2026-12-30.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class KokoroVoiceInfo:
    voice_id: str
    sid: int
    language: str
    espeak_voice: str
    credit: str


_KOKORO_CREDIT = (
    "Voix de synthèse : Kokoro-82M (hexgrad, Apache-2.0, "
    "https://huggingface.co/hexgrad/Kokoro-82M), voix {voice}."
)

KOKORO_VOICES: dict[str, KokoroVoiceInfo] = {
    "af_heart": KokoroVoiceInfo(
        "af_heart", 3, "en", "en-us",
        _KOKORO_CREDIT.format(voice="af_heart")),
    "am_michael": KokoroVoiceInfo(
        "am_michael", 16, "en", "en-us",
        _KOKORO_CREDIT.format(voice="am_michael")),
    "bf_emma": KokoroVoiceInfo(
        "bf_emma", 21, "en", "en",
        _KOKORO_CREDIT.format(voice="bf_emma")),
    "bm_george": KokoroVoiceInfo(
        "bm_george", 26, "en", "en",
        _KOKORO_CREDIT.format(voice="bm_george")),
    # Non retenue au casting (français à recaster) : explicite uniquement.
    "ff_siwis": KokoroVoiceInfo(
        "ff_siwis", 30, "fr", "fr",
        _KOKORO_CREDIT.format(voice="ff_siwis")
        + " Voix entraînée sur la SIWIS French Speech Synthesis Database "
          "(Yamagishi et al., University of Edinburgh, 2017, CC BY 4.0)."),
}

# Voix Kokoro par défaut par langue : anglais seulement. Le français n'a
# pas de voix Kokoro retenue (casting rejeté) et reste sur Piper.
KOKORO_DEFAULT_VOICE_BY_LANGUAGE = {"en": "af_heart"}

ENGINES = ("kokoro", "piper")


class TtsError(RuntimeError):
    pass


def resolve_engine_voice(
    tip: Tip,
    engine: str | None = None,
    voice_override: str | None = None,
) -> tuple[str, str]:
    """(moteur, voix) par défaut : Kokoro af_heart en anglais, Piper en
    français (inchangé, à recaster). Une voix explicite connue déduit son
    moteur ; un moteur explicite incompatible avec la voix est une erreur.
    """
    if engine is not None and engine not in ENGINES:
        raise TtsError(f"moteur inconnu : {engine!r} (kokoro ou piper)")
    if voice_override:
        inferred = "kokoro" if voice_override in KOKORO_VOICES else "piper"
        if engine is not None and engine != inferred:
            raise TtsError(
                f"la voix {voice_override!r} est une voix {inferred}, "
                f"pas {engine} : corrige --engine ou --voice")
        return inferred, voice_override
    if engine == "kokoro":
        voice_id = KOKORO_DEFAULT_VOICE_BY_LANGUAGE.get(tip.language)
        if voice_id is None:
            raise TtsError(
                f"aucune voix Kokoro retenue pour la langue "
                f"{tip.language!r} (français à recaster) : utilise "
                f"--engine piper (défaut français) ou choisis explicitement "
                f"une voix Kokoro avec --voice")
        return "kokoro", voice_id
    if engine == "piper":
        voice_id = DEFAULT_VOICE_BY_LANGUAGE.get(tip.language)
        if voice_id is None:
            raise TtsError(
                f"aucune voix Piper par défaut vérifiée pour la langue "
                f"{tip.language!r} : choisis une voix avec --voice après "
                f"avoir vérifié sa licence, ou rends avec --no-voice")
        return "piper", voice_id
    if tip.language in KOKORO_DEFAULT_VOICE_BY_LANGUAGE:
        return "kokoro", KOKORO_DEFAULT_VOICE_BY_LANGUAGE[tip.language]
    voice_id = DEFAULT_VOICE_BY_LANGUAGE.get(tip.language)
    if voice_id is None:
        raise TtsError(
            f"aucune voix par défaut vérifiée pour la langue "
            f"{tip.language!r} : choisis une voix avec --voice après avoir "
            f"vérifié sa licence (MODEL_CARD + chaîne d'entraînement), "
            f"ou rends avec --no-voice")
    return "piper", voice_id


def resolve_voice_id(tip: Tip, override: str | None = None,
                     engine: str | None = None) -> str:
    return resolve_engine_voice(tip, engine, override)[1]


def default_length_scale(voice_id: str) -> float:
    info = VERIFIED_VOICES.get(voice_id)
    return info.length_scale if info is not None else 1.0


def voice_credit(voice_id: str, engine: str | None = None) -> str:
    kokoro = KOKORO_VOICES.get(voice_id)
    if kokoro is not None and engine != "piper":
        return kokoro.credit
    info = VERIFIED_VOICES.get(voice_id)
    if info is not None:
        return info.credit
    return (
        f"Voix de synthèse : Piper, voix {voice_id} "
        f"(licence à vérifier sur son MODEL_CARD avant publication)."
    )


def voice_model_paths(voice_id: str, cache_dir: Path) -> tuple[Path, Path, Path]:
    voices_dir = cache_dir / "tts" / "voices"
    return (
        voices_dir / f"{voice_id}.onnx",
        voices_dir / f"{voice_id}.onnx.json",
        voices_dir / f"{voice_id}.MODEL_CARD",
    )


def _model_card_url(voice_id: str) -> str:
    match = _VOICE_PATTERN.match(voice_id)
    if not match:
        raise TtsError(f"nom de voix Piper invalide : {voice_id!r}")
    family = match.group("family")
    lang_code = f"{family}_{match.group('region')}"
    return (
        f"{PIPER_VOICES_BASE}/{family}/{lang_code}/{match.group('name')}/"
        f"{match.group('quality')}/MODEL_CARD?download=true"
    )


def download_voice(voice_id: str, cache_dir: Path) -> Path:
    """Télécharge explicitement un modèle de voix dans le cache local.

    Récupère aussi le MODEL_CARD (licence/provenance) et refuse les copies
    dérivées de la voix lessac, dont la licence de recherche interdit
    l'usage commercial.
    """
    try:
        from piper_tts.download_voices import download_voice as _download
    except ImportError as exc:
        raise TtsError(
            "piper-tts n'est pas installé : pip install -e '.[tts]'"
        ) from exc
    model_path, _config_path, card_path = voice_model_paths(voice_id, cache_dir)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    _download(voice_id, model_path.parent)
    request = urllib.request.Request(
        _model_card_url(voice_id),
        headers={"User-Agent": "geoguessr-tips/0.1 (voice download)"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        card_path.write_bytes(response.read())
    card = card_path.read_text(encoding="utf-8", errors="replace").lower()
    if "lessac" in card:
        raise TtsError(
            f"la copie téléchargée de {voice_id} dérive de la voix lessac "
            f"(licence de recherche, usage commercial interdit) : "
            f"voir {card_path}. Choisis une voix de la liste commerciale "
            f"officielle de Piper."
        )
    return model_path


# --------------------------------------------------------------------------
# Texte parlé : la voix lit une version adaptée (prononciation), les
# sous-titres gardent le texte éditorial d'origine.
# --------------------------------------------------------------------------

_PRONUNCIATIONS = {
    "en": [
        (r"\bgeoguessr\b", "Geo Guesser"),
        (r"\bUK\b", "U.K."),
        (r"\bcalle\b", "cah-yeh"),
        (r"\brua\b", "roo-ah"),
        (r"\bsalida\b", "sah-lee-dah"),
        (r"\bsaída\b", "sah-ee-dah"),
        (r"\bsaida\b", "sah-ee-dah"),
        (r"\bchaussée\b", "show-say"),
        (r"\bsteenweg\b", "stain-vekh"),
        (r"\bkei\b", "kay"),
    ],
    "fr": [
        (r"\bgeoguessr\b", "Geo Guesser"),
    ],
}

_FR_DIGITS = {
    "00": "zéro zéro", "01": "zéro un", "02": "zéro deux",
    "03": "zéro trois", "04": "zéro quatre", "05": "zéro cinq",
    "06": "zéro six", "07": "zéro sept", "08": "zéro huit",
    "09": "zéro neuf",
}


# Kokoro prononce les mots étrangers tels quels (casting) : pas de
# réécriture phonétique type calle -> « cah-yeh », réservée à Piper.
_PRONUNCIATIONS_KOKORO = {
    "en": [(r"\bgeoguessr\b", "Geo Guesser"), (r"\bUK\b", "U.K.")],
    "fr": [(r"\bgeoguessr\b", "Geo Guesser")],
}


def spoken_text(text: str, language: str, engine: str = "piper") -> str:
    """Adapte un texte éditorial pour la synthèse vocale."""
    spoken = text.replace("—", ", ").replace("–", ", ")
    spoken = spoken.replace('"', "").replace("«", "").replace("»", "")
    spoken = spoken.replace("+", " plus ")
    spoken = spoken.replace("/", " ou " if language == "fr" else " or ")
    spoken = re.sub(r"\s*:\s*", ", ", spoken)
    table = _PRONUNCIATIONS_KOKORO if engine == "kokoro" else _PRONUNCIATIONS
    for pattern, replacement in table.get(language, []):
        spoken = re.sub(pattern, replacement, spoken, flags=re.IGNORECASE)
    if language == "fr":
        spoken = re.sub(
            r"\b(0\d)\b", lambda m: _FR_DIGITS[m.group(1)], spoken
        )
    else:
        spoken = re.sub(r"\b0(\d)\b", r"zero \1", spoken)
    spoken = re.sub(r"\s+", " ", spoken).strip()
    spoken = re.sub(r"\s+([,.!?])", r"\1", spoken)
    return spoken


# --------------------------------------------------------------------------
# Prosodie Kokoro (casting validé) : phrases séparées, pauses explicites
# --------------------------------------------------------------------------

_SENTENCE_RE = re.compile(r"[^.!?…]+[.!?…]*")


def split_sentences(text: str) -> list[str]:
    """Découpe en phrases (ponctuation finale conservée)."""
    return [m.strip() for m in _SENTENCE_RE.findall(text) if m.strip()]


def sentence_pause(sentence: str) -> float:
    """Pause fixe historique (variation désactivée) : question/
    exclamation 0,6 s, phrase très courte 0,45 s, sinon 0,5 s."""
    stripped = sentence.rstrip()
    if stripped.endswith(("?", "!")):
        return 0.6
    if len(stripped.split()) <= 2:
        return 0.45
    return 0.5


# --------------------------------------------------------------------------
# Variation des pauses pilotée par les statistiques de parole humaine
# (rapport output/voice-casting-4/stats-parole-humaine.md, 2026-12-30) :
# pause de frontière de phrase médiane 350–800 ms, pause interne
# (virgule) 150–450 ms, CV des durées de pause >= 0,30 (distribution
# humaine large et asymétrique, log-normale — Campione & Véronis 2002),
# silence interne 8–18 %. Nos anciennes pauses quasi identiques
# donnaient un CV ~0,05 : marqueur robotique classique.
# --------------------------------------------------------------------------

# Types de frontière après une clause parlée.
PAUSE_KINDS = ("sentence", "question", "comma", "clue", "scene")


@dataclass(frozen=True)
class PausePolicy:
    """Durées de pause variées, déterministes à graine égale.

    Chaque type de frontière a une médiane et des bornes issues des
    plages humaines ; les durées sont tirées en log-normale
    (``sigma`` 0,45 → CV théorique ~0,47 avant bornage) par quantiles stratifiés
    permutés par la graine : la distribution visée est obtenue même
    sur le petit nombre de pauses d'une vidéo, sans dépasser les
    bornes. ``enabled=False`` reproduit les pauses fixes historiques.
    """

    enabled: bool = True
    sigma: float = 0.45
    # kind -> (médiane, min, max) en secondes.
    ranges: tuple = (
        # Planchers relevés après écoute du pilote (2026-12-30) :
        # Jean-Guy percevait des enchaînements trop rapides entre
        # phrases (plancher scène 0,28 s, phrases à 0,39–0,45 s).
        # Minimum nettement audible entre phrases/scènes (0,50 s),
        # variabilité conservée au-dessus du plancher, bornes hautes
        # dans les plages humaines (phrase 350–800 ms).
        ("sentence", 0.58, 0.50, 0.85),   # frontière de phrase
        ("question", 0.62, 0.50, 0.90),   # question/exclamation, hook
        ("comma", 0.22, 0.18, 0.38),      # pause interne
        ("clue", 0.34, 0.26, 0.55),       # avant révélation / mot-clé
        ("scene", 0.58, 0.50, 0.90),      # changement de scène/segment
    )

    def range_for(self, kind: str) -> tuple[float, float, float]:
        for name, median, low, high in self.ranges:
            if name == kind:
                return median, low, high
        raise ValueError(f"type de pause inconnu : {kind!r}")


DEFAULT_PAUSE_POLICY = PausePolicy()
NO_PAUSE_VARIATION = PausePolicy(enabled=False)


def _seeded_rng(seed: str) -> random.Random:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def varied_pauses(kinds: list[str], seed: str,
                  policy: PausePolicy = DEFAULT_PAUSE_POLICY
                  ) -> list[float]:
    """Une durée par frontière, déterministe pour (kinds, seed, policy).

    Quantiles stratifiés de la log-normale par type de frontière,
    permutés par la graine : reproductible, bornes respectées, CV
    proche de la cible même sur quelques pauses.
    """
    if not policy.enabled:
        fixed = {"sentence": 0.5, "question": 0.6, "comma": 0.25,
                 "clue": 0.45, "scene": KOKORO_PAUSE_SECONDS}
        return [fixed[kind] for kind in kinds]
    rng = _seeded_rng(seed)
    normal = statistics.NormalDist()
    # Quantiles stratifiés sur l'ensemble des frontières (pas par
    # type) : sur les ~20 pauses d'une vidéo, stratifier par type
    # écraserait la dispersion (CV mesuré 0,26) ; la grille globale
    # permutée par la graine garantit le CV cible tout en gardant
    # médiane et bornes propres à chaque type.
    offset = rng.random()
    ranks = list(range(len(kinds)))
    rng.shuffle(ranks)
    result = []
    for index, kind in enumerate(kinds):
        median, low, high = policy.range_for(kind)
        quantile = (ranks[index] + 0.5 + (offset - 0.5) * 0.6) / len(kinds)
        quantile = min(0.98, max(0.02, quantile))
        value = median * math.exp(policy.sigma * normal.inv_cdf(quantile))
        result.append(round(min(high, max(low, value)), 3))
    return result


_CLAUSE_RE = re.compile(r"[^,;:]+[,;:]?|[^,;:]+$")


def split_clauses(text: str) -> list[tuple[str, str | None]]:
    """Découpe un texte parlé en clauses + type de frontière qui suit.

    Frontières : ``question`` (?/!), ``sentence`` (.…), ``clue``
    (virgule après une amorce courte type « Clue one, » ou avant une
    révélation), ``comma`` (autre virgule/point-virgule). La dernière
    clause a une frontière ``None`` (la pause de scène suit).

    Deux fusions pour une ouverture nerveuse (retour Jean-Guy
    2026-12-31 : « Poland » dit assez lentement, impression de
    début ralenti exprès) : une phrase très courte à virgule
    (« Poland, Czechia. ») est synthétisée d'un bloc — avant, chaque
    nom isolé subissait l'allongement final d'une clause d'un mot
    plus deux pauses (~2,7 s avant la question) ; et une amorce
    d'un seul mot (« Today, two clues… ») reste collée à sa phrase,
    la prosodie du modèle marque la virgule sans pause artificielle.
    Les pauses validées ailleurs (phrases, questions, scènes,
    amorces « Clue one, », révélations « Calle, keep… ») ne
    changent pas : seuls les adverbes d'ouverture fusionnent.
    """
    _OPENING_ADVERBS = {"today", "now", "first", "finally",
                        "meanwhile", "next", "then"}
    clauses: list[tuple[str, str | None]] = []
    sentences = split_sentences(text) or [text]
    for s_index, sentence in enumerate(sentences):
        parts = [m.strip() for m in _CLAUSE_RE.findall(sentence)
                 if m.strip()]
        if len(sentence.rstrip(".?!").split()) <= 3:
            parts = [sentence.strip()]
        elif (len(parts) > 1
                and parts[0].rstrip(",;:").lower() in _OPENING_ADVERBS):
            parts = [f"{parts[0]} {parts[1]}"] + parts[2:]
        if not parts:
            continue
        for p_index, part in enumerate(parts):
            last_part = p_index == len(parts) - 1
            if last_part:
                if s_index == len(sentences) - 1:
                    kind = None
                elif sentence.rstrip().endswith(("?", "!")):
                    kind = "question"
                else:
                    kind = "sentence"
            elif len(part.rstrip(",;:").split()) <= 3:
                kind = "clue"
            else:
                kind = "comma"
            clauses.append((part, kind))
    return clauses


def plan_clause_pauses(text: str, seed: str,
                       policy: PausePolicy = DEFAULT_PAUSE_POLICY
                       ) -> tuple[list[str], list[float]]:
    """Clauses à synthétiser et pause après chacune (0 pour la dernière)."""
    clauses = split_clauses(text)
    kinds = [kind for _clause, kind in clauses if kind is not None]
    durations = varied_pauses(kinds, seed, policy)
    pauses: list[float] = []
    iterator = iter(durations)
    for _clause, kind in clauses:
        pauses.append(next(iterator) if kind is not None else 0.0)
    return [clause for clause, _kind in clauses], pauses


# --------------------------------------------------------------------------
# Moteur de synthèse (interface minimale, simulable dans les tests)
# --------------------------------------------------------------------------

class SpeechEngine(Protocol):
    def synthesize(self, text: str, voice_id: str, out_path: Path,
                   pauses: list[float] | None = None) -> float:
        """Écrit un WAV PCM 16 bits mono, retourne sa durée en secondes.

        ``pauses`` : durées de silence après chaque clause (Kokoro) ;
        les moteurs qui ne découpent pas en clauses l'ignorent.
        """
        ...


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


class PiperEngine:
    """Moteur Piper local ; le modèle est chargé une fois par voix."""

    def __init__(self, cache_dir: Path, length_scale: float = 1.0):
        self.cache_dir = cache_dir
        self.length_scale = length_scale
        self._voices: dict[str, object] = {}

    def _load(self, voice_id: str):
        if voice_id in self._voices:
            return self._voices[voice_id]
        try:
            from piper_tts import PiperVoice
        except ImportError as exc:
            raise TtsError(
                "piper-tts n'est pas installé : pip install -e '.[tts]' "
                "(ou rends avec --no-voice)"
            ) from exc
        model_path, _config, _card = voice_model_paths(voice_id, self.cache_dir)
        if not model_path.is_file():
            raise TtsError(
                f"modèle de voix absent du cache : {model_path}. "
                f"Relance avec --download-voices pour le télécharger "
                f"explicitement (~60 Mo, cache local hors repo)."
            )
        voice = PiperVoice.load(model_path)
        self._voices[voice_id] = voice
        return voice

    def synthesize(self, text: str, voice_id: str, out_path: Path,
                   pauses: list[float] | None = None) -> float:
        from piper_tts import SynthesisConfig

        voice = self._load(voice_id)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(".tmp.wav")
        config = SynthesisConfig(
            length_scale=self.length_scale,
            sentence_silence=SENTENCE_SILENCE_SECONDS,
        )
        with wave.open(str(tmp_path), "wb") as wav_file:
            voice.synthesize_wav(text, wav_file, syn_config=config)
        tmp_path.replace(out_path)
        return wav_duration(out_path)


# --------------------------------------------------------------------------
# Moteur Kokoro (ONNX via sherpa-onnx, phonémisation espeak)
# --------------------------------------------------------------------------

_KOKORO_REQUIRED_FILES = ("model.onnx", "voices.bin", "tokens.txt",
                          "lexicon-us-en.txt")


def kokoro_model_dir(cache_dir: Path) -> Path | None:
    """Dossier du modèle Kokoro dans le cache, ou None s'il est absent.
    Reconnaît aussi l'ancien cache de casting (mêmes fichiers)."""
    for candidate in (cache_dir / "tts" / "kokoro" / KOKORO_MODEL_NAME,
                      cache_dir / "casting" / KOKORO_MODEL_NAME):
        if all((candidate / name).is_file()
               for name in _KOKORO_REQUIRED_FILES):
            return candidate
    return None


def download_kokoro(cache_dir: Path) -> Path:
    """Télécharge explicitement le modèle Kokoro ONNX (~350 Mo) dans
    ``cache/tts/kokoro/`` (hors repo). Jamais appelé sans
    ``--download-voices``."""
    dest_root = cache_dir / "tts" / "kokoro"
    existing = kokoro_model_dir(cache_dir)
    if existing is not None:
        return existing
    dest_root.mkdir(parents=True, exist_ok=True)
    archive = dest_root / f"{KOKORO_MODEL_NAME}.tar.bz2"
    request = urllib.request.Request(
        KOKORO_MODEL_URL,
        headers={"User-Agent": "geoguessr-tips/0.1 (kokoro download)"})
    with urllib.request.urlopen(request, timeout=120) as response, \
            open(archive, "wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)
    with tarfile.open(archive, "r:bz2") as tar:
        tar.extractall(dest_root, filter="data")
    archive.unlink(missing_ok=True)
    model_dir = kokoro_model_dir(cache_dir)
    if model_dir is None:
        raise TtsError(
            f"modèle Kokoro incomplet après téléchargement dans "
            f"{dest_root} (fichiers attendus : "
            f"{', '.join(_KOKORO_REQUIRED_FILES)})")
    return model_dir


def _phonemize_espeak(text: str, espeak_voice: str) -> list[list[str]]:
    """Phonèmes espeak par phrase. Voie du casting : ``piper_phonemize`` ;
    repli sur le phonémiseur espeak-ng de piper-tts (même bibliothèque)
    car piper_phonemize n'est pas publié sur PyPI."""
    try:
        from piper_phonemize import phonemize_espeak
        return phonemize_espeak(text, espeak_voice)
    except ImportError:
        pass
    try:
        from piper_tts.phonemize_espeak import EspeakPhonemizer
    except ImportError as exc:
        raise TtsError(
            "phonémisation espeak absente : pip install -e '.[kokoro]' "
            "(sherpa-onnx + piper-tts), ou rends avec --engine piper / "
            "--no-voice") from exc
    return EspeakPhonemizer().phonemize(espeak_voice, text)


# Mots étrangers prononcés dans leur langue (retour d'écoute
# 2026-12-30 : calle/rua/salida/saída dits « à l'anglaise » sonnaient
# bizarrement ; validé après bascule es/pt, règle à garder pour tous
# les projets). Le MÉCANISME générique vit dans le projet commun
# atelier-commun (``atelier_commun.prononciation`` : lexique
# mot -> voix espeak, phonémisation espeak basculée dans la langue du
# mot, phonèmes injectés dans la clause principale). Ici ne vivent
# que le LEXIQUE spécifique GeoGuessr (data/common/lexicon/
# pronunciation.json, à étendre au fil des tips), et
# un repli local synchronisé du mécanisme pour garder ce repo
# autonome quand le projet commun n'est pas découvrable (même
# découverte que le vérificateur robot, voir robot.py).
# Tous les phonèmes produits (ʎ, ð, ʁ, ɐ…) existent dans les tokens
# du modèle Kokoro multi-langue, vérifié.
_foreign_word_voices: dict | None = None


def foreign_word_voices() -> dict:
    """Lexique de prononciation du projet, source unique :
    ``data/common/lexicon/pronunciation.json`` (partagé par tous les
    formats, étendu au fil des tips, rien en double dans le code)."""
    global _foreign_word_voices
    if _foreign_word_voices is None:
        words = load_common_json("lexicon/pronunciation.json")["words"]
        _foreign_word_voices = {str(k).lower(): str(v)
                                for k, v in words.items()}
    return _foreign_word_voices


def _foreign_re() -> re.Pattern:
    voices = foreign_word_voices()
    return re.compile(
        r"\b(" + "|".join(re.escape(word) for word in
                          sorted(voices, key=len, reverse=True))
        + r")\b",
        re.IGNORECASE,
    )

_common_prononciation = ...  # ... = pas encore cherché, None = absent


def _load_common_prononciation():
    """Module ``atelier_commun.prononciation`` du projet commun, ou None.

    Découverte alignée sur robot.py : paquet importable, sinon
    ``ATELIER_COMMUN_HOME``, ``~/workspace/atelier-commun``,
    ``./atelier-commun``, ``../atelier-commun`` (dossier ``src/``).
    """
    global _common_prononciation
    if _common_prononciation is not ...:
        return _common_prononciation
    _common_prononciation = None
    try:
        module = importlib.import_module("atelier_commun.prononciation")
        if hasattr(module, "phonemize_mixed"):
            _common_prononciation = module
            return module
    except ImportError:
        pass
    homes = []
    env_home = os.environ.get("ATELIER_COMMUN_HOME")
    if env_home:
        homes.append(Path(env_home).expanduser())
    else:
        homes += [Path.home() / "workspace" / "atelier-commun",
                  Path.cwd() / "atelier-commun",
                  Path.cwd().parent / "atelier-commun"]
    for home in homes:
        path = home / "src" / "atelier_commun" / "prononciation.py"
        if not path.is_file():
            continue
        # Chargement par chemin de fichier, sans toucher à sys.path :
        # le module est autonome (aucun import relatif) et on ne
        # pollue pas l'espace de noms atelier_commun (découverte du
        # vérificateur robot, voir robot.py).
        try:
            spec = importlib.util.spec_from_file_location(
                "atelier_commun_prononciation", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except (ImportError, AttributeError, OSError):
            continue
        if hasattr(module, "phonemize_mixed"):
            _common_prononciation = module
            return module
    return None


def _phonemize_mixed_local(text: str, base_voice: str) -> list[list[str]]:
    """Repli local synchronisé de ``atelier_commun.prononciation``.

    Copie du mécanisme commun (même algorithme, lexique du projet) :
    ne sert que si le projet commun est introuvable, pour que ce repo
    reste autonome. Toute évolution du mécanisme se fait d'abord dans
    atelier-commun, puis est resynchronisée ici.
    """
    pattern = _foreign_re()
    if not pattern.search(text):
        return _phonemize_espeak(text, base_voice)
    phonemes: list[str] = []
    pos = 0
    for match in pattern.finditer(text):
        if match.start() > pos:
            for sentence in _phonemize_espeak(text[pos:match.start()],
                                              base_voice):
                phonemes.extend(sentence)
        voice = foreign_word_voices()[match.group(1).lower()]
        for sentence in _phonemize_espeak(match.group(1), voice):
            phonemes.extend(sentence)
        phonemes.append(" ")
        pos = match.end()
    if pos < len(text):
        for sentence in _phonemize_espeak(text[pos:], base_voice):
            phonemes.extend(sentence)
    # Espaces doublés ou en bord : nettoyés, ponctuation conservée.
    cleaned: list[str] = []
    for phoneme in phonemes:
        if phoneme == " " and (not cleaned or cleaned[-1] in (" ", ",")):
            continue
        cleaned.append(phoneme)
    while cleaned and cleaned[-1] == " ":
        cleaned.pop()
    return [cleaned]


def phonemize_mixed(text: str, base_voice: str) -> list[list[str]]:
    """Phonèmes d'une clause, mots étrangers phonémisés dans leur langue.

    Délègue au mécanisme commun ``atelier_commun.prononciation`` avec
    le lexique GeoGuessr quand le projet commun est découvrable ;
    repli local synchronisé sinon. Sans mot étranger connu, identique
    à ``_phonemize_espeak``.
    """
    common = _load_common_prononciation()
    if common is None:
        return _phonemize_mixed_local(text, base_voice)
    return common.phonemize_mixed(
        text, base_voice, foreign_word_voices(),
        phonemizer=_phonemize_espeak)


class KokoroEngine:
    """Kokoro-82M ONNX via sherpa-onnx : clauses synthétisées
    séparément, pauses explicites variées (``PausePolicy``, plages
    humaines), ``speed`` 0,90 par défaut (af_heart verrouillée),
    crête normalisée à −1 dB.
    """

    def __init__(self, cache_dir: Path,
                 speed: float = KOKORO_DEFAULT_SPEED):
        self.cache_dir = cache_dir
        self.speed = speed
        self._tts = None

    def _load(self):
        if self._tts is not None:
            return self._tts
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise TtsError(
                "sherpa-onnx n'est pas installé : "
                "pip install -e '.[kokoro]' (ou rends avec "
                "--engine piper / --no-voice)") from exc
        model_dir = kokoro_model_dir(self.cache_dir)
        if model_dir is None:
            raise TtsError(
                f"modèle Kokoro absent du cache : "
                f"{self.cache_dir / 'tts' / 'kokoro' / KOKORO_MODEL_NAME}. "
                f"Relance avec --download-voices pour le télécharger "
                f"explicitement (~350 Mo, cache local hors repo), ou "
                f"rends avec --engine piper.")
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(model_dir / "model.onnx"),
                    voices=str(model_dir / "voices.bin"),
                    tokens=str(model_dir / "tokens.txt"),
                    lexicon=(f"{model_dir / 'lexicon-us-en.txt'},"
                             f"{model_dir / 'lexicon-zh.txt'}"),
                ),
                num_threads=4, debug=False),
            max_num_sentences=1)
        self._tts = sherpa_onnx.OfflineTts(config)
        return self._tts

    def synthesize(self, text: str, voice_id: str, out_path: Path,
                   pauses: list[float] | None = None) -> float:
        import sherpa_onnx

        info = KOKORO_VOICES.get(voice_id)
        if info is None:
            raise TtsError(
                f"voix Kokoro inconnue : {voice_id!r} (connues : "
                f"{', '.join(sorted(KOKORO_VOICES))})")
        tts = self._load()
        sample_rate = tts.sample_rate
        samples: list[float] = []
        if pauses is None:
            # Appel direct sans plan : pauses variées, graine = texte.
            clauses, pauses = plan_clause_pauses(text, seed=text)
        else:
            clauses = [clause for clause, _kind in split_clauses(text)]
            if len(pauses) != len(clauses):
                raise TtsError(
                    f"plan de pauses incohérent : {len(pauses)} pause(s) "
                    f"pour {len(clauses)} clause(s)")
        def synth_clause(clause: str, speed: float) -> list[float]:
            phonemes = phonemize_mixed(clause, info.espeak_voice)
            gen = sherpa_onnx.GenerationConfig()
            gen.sid = info.sid
            gen.speed = speed
            gen.phoneme_codepoints = [
                [ord(c) for c in "".join(sentence_phonemes)]
                for sentence_phonemes in phonemes
            ]
            audio = tts.generate("", gen)
            clause_samples = [float(x) for x in audio.samples]
            # Rogner les silences de bord de chaque clause (le modèle en
            # ajoute à chaque fragment) : la pause entendue doit être
            # celle planifiée, pas planifiée + rembourrage du modèle.
            audible = [i for i, x in enumerate(clause_samples)
                       if abs(x) > 0.015]
            if audible:
                pad = round(sample_rate * 0.03)
                clause_samples = clause_samples[
                    max(0, audible[0] - pad):audible[-1] + 1 + pad]
            return clause_samples

        for index, clause in enumerate(clauses):
            clause_samples = synth_clause(clause, self.speed)
            # Régularisation du débit (retour d'écoute 2026-12-30 :
            # certaines clauses partaient « super rapidement »,
            # jusqu'à ~264 mots/min mesurés, contre 155–190 en parole
            # humaine expressive). Clause de 3+ mots au-dessus du
            # plafond : régénérée plus lentement, bornée.
            words = len(clause.split())
            duration = len(clause_samples) / sample_rate
            if words >= 3 and duration > 0:
                wpm = words / duration * 60
                if wpm > MAX_CLAUSE_WPM:
                    slower = max(0.72, self.speed * MAX_CLAUSE_WPM / wpm)
                    if slower < self.speed - 0.01:
                        clause_samples = synth_clause(clause, slower)
            samples.extend(clause_samples)
            if pauses[index] > 0:
                samples.extend(
                    [0.0] * round(sample_rate * pauses[index]))
        # Fondu 10 ms aux extrémités + normalisation crête −1 dB (casting).
        fade = min(int(sample_rate * 0.01), len(samples) // 2)
        for i in range(fade):
            factor = i / fade if fade else 1.0
            samples[i] *= factor
            samples[-1 - i] *= factor
        peak = max((abs(x) for x in samples), default=0.0) or 1.0
        scale = KOKORO_PEAK / peak
        pcm = array("h", (max(-32768, min(32767, round(x * scale * 32767)))
                          for x in samples))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(".tmp.wav")
        with wave.open(str(tmp_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm.tobytes())
        tmp_path.replace(out_path)
        return wav_duration(out_path)


# --------------------------------------------------------------------------
# Plan de narration : segments parlés calés sur l'audio réel
# --------------------------------------------------------------------------

@dataclass
class NarrationSegment:
    kind: str  # "scene" | "recap" | "cta"
    frame_index: int
    text: str  # texte éditorial (sous-titre principal)
    subtitle_en: str | None
    spoken: str = ""
    audio_path: Path | None = None
    audio_duration: float = 0.0
    clause_pauses: list[float] = field(default_factory=list)
    pause_duration: float = 0.0  # pause de scène après le segment
    frame_duration: float = 0.0
    start: float = 0.0


@dataclass
class NarrationPlan:
    voice_id: str
    engine: str = "piper"
    segments: list[NarrationSegment] = field(default_factory=list)

    @property
    def frame_durations(self) -> list[float]:
        durations: dict[int, float] = {}
        for segment in self.segments:
            durations[segment.frame_index] = (
                durations.get(segment.frame_index, 0.0) + segment.frame_duration
            )
        return [durations[i] for i in sorted(durations)]

    @property
    def total_duration(self) -> float:
        return sum(self.frame_durations)


def segment_specs(tip: Tip) -> list[NarrationSegment]:
    """Segments à parler : scènes, puis récap, puis CTA (frames distinctes)."""
    segments = [
        NarrationSegment(
            kind="scene",
            frame_index=i,
            text=scene.voiceover,
            subtitle_en=scene.subtitle_en,
        )
        for i, scene in enumerate(tip.scenes)
    ]
    # Tableau récap deux pays : un segment parlé par catégorie, la ligne
    # correspondante se remplit à l'écran pendant la phrase.
    if tip.recap_table:
        for row in tip.recap_table:
            segments.append(NarrationSegment(
                kind="recap",
                frame_index=len(segments),
                text=row.voiceover,
                subtitle_en=row.subtitle_en,
            ))
    else:
        segments.append(NarrationSegment(
            kind="recap",
            frame_index=len(tip.scenes),
            text=tip.recap,
            subtitle_en=tip.recap_subtitle_en,
        ))
    segments.append(NarrationSegment(
        kind="cta",
        frame_index=len(segments),
        text=tip.cta,
        subtitle_en=tip.cta_subtitle_en,
    ))
    return segments


def _audio_cache_path(cache_dir: Path, voice_id: str, spoken: str,
                      length_scale: float, engine: str = "piper",
                      speed: float = KOKORO_DEFAULT_SPEED,
                      pauses: list[float] | None = None) -> Path:
    payload = json.dumps(
        {
            "engine": engine,
            "voice": voice_id,
            "text": spoken,
            "length_scale": length_scale if engine == "piper" else None,
            "speed": speed if engine == "kokoro" else None,
            "sentence_silence": (
                SENTENCE_SILENCE_SECONDS if engine == "piper" else None),
            "prosody": ("clauses+pauses-variees-v2-plancher+debit+es-pt"
                        if engine == "kokoro" else None),
            "pauses": ([round(p, 3) for p in pauses]
                       if engine == "kokoro" and pauses is not None
                       else None),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return cache_dir / "tts" / "audio" / f"{voice_id}-{digest}.wav"


def build_narration(
    tip: Tip,
    engine: SpeechEngine,
    voice_id: str,
    cache_dir: Path,
    pause_seconds: float | None = None,
    length_scale: float = 1.0,
    engine_name: str = "piper",
    speed: float = KOKORO_DEFAULT_SPEED,
    pause_policy: PausePolicy = DEFAULT_PAUSE_POLICY,
    pause_seed: str | None = None,
) -> NarrationPlan:
    """Synthétise chaque segment (cache par hash) et cale les durées.

    Pauses : clauses internes et changements de scène tirés dans les
    plages humaines (``PausePolicy``), graine stable par tip (défaut :
    ``tip.id``) pour un rendu reproductible. ``pause_seconds`` explicite
    force une pause de scène fixe ; ``pause_policy.enabled=False``
    reproduit les pauses fixes historiques. Les durées de frames et
    les sous-titres restent calés sur l'audio réel + pause du segment.
    """
    plan = NarrationPlan(voice_id=voice_id, engine=engine_name,
                         segments=segment_specs(tip))
    seed = pause_seed if pause_seed is not None else tip.id
    scene_pauses = varied_pauses(
        ["scene"] * len(plan.segments), f"{seed}:scenes", pause_policy)
    start = 0.0
    for index, segment in enumerate(plan.segments):
        segment.spoken = spoken_text(segment.text, tip.language,
                                     engine=engine_name)
        pauses: list[float] | None = None
        if engine_name == "kokoro":
            _clauses, pauses = plan_clause_pauses(
                segment.spoken, f"{seed}:{index}:{segment.kind}",
                pause_policy)
            segment.clause_pauses = pauses
        audio_path = _audio_cache_path(
            cache_dir, voice_id, segment.spoken, length_scale,
            engine=engine_name, speed=speed, pauses=pauses
        )
        if audio_path.is_file():
            duration = wav_duration(audio_path)
        else:
            duration = engine.synthesize(segment.spoken, voice_id,
                                         audio_path, pauses=pauses)
        segment.audio_path = audio_path
        segment.audio_duration = duration
        if pause_seconds is not None:
            segment.pause_duration = pause_seconds
        elif pause_policy.enabled:
            segment.pause_duration = scene_pauses[index]
            if index == len(plan.segments) - 1:
                # Fin de vidéo : pas de longue respiration finale.
                segment.pause_duration = min(segment.pause_duration, 0.30)
        else:
            segment.pause_duration = (
                KOKORO_PAUSE_SECONDS if engine_name == "kokoro"
                else DEFAULT_PAUSE_SECONDS)
        segment.frame_duration = duration + segment.pause_duration
        segment.start = start
        start += segment.frame_duration
    return plan


# --------------------------------------------------------------------------
# Piste audio complète : segments + silences, 44,1 kHz mono PCM 16 bits
# --------------------------------------------------------------------------

def _read_pcm16_mono(path: Path) -> tuple[int, array]:
    with wave.open(str(path), "rb") as wav:
        if wav.getsampwidth() != 2:
            raise TtsError(f"WAV non PCM 16 bits : {path}")
        channels = wav.getnchannels()
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    samples = array("h")
    samples.frombytes(frames)
    if channels > 1:
        mono = array("h", bytes(2 * (len(samples) // channels)))
        for i in range(len(mono)):
            total = sum(samples[i * channels + c] for c in range(channels))
            mono[i] = total // channels
        samples = mono
    return rate, samples


def _resample(samples: array, from_rate: int, to_rate: int) -> array:
    if from_rate == to_rate or not samples:
        return samples
    out_len = round(len(samples) * to_rate / from_rate)
    out = array("h", bytes(2 * out_len))
    ratio = from_rate / to_rate
    last = len(samples) - 1
    for i in range(out_len):
        pos = i * ratio
        index = int(pos)
        if index >= last:
            out[i] = samples[last]
        else:
            frac = pos - index
            out[i] = round(samples[index] * (1 - frac) + samples[index + 1] * frac)
    return out


def build_timeline_wav(plan: NarrationPlan, out_path: Path) -> Path:
    """Assemble la piste voix complète, silences de pause inclus."""
    timeline = array("h")
    for segment in plan.segments:
        if segment.audio_path is None:
            raise TtsError("segment sans audio : plan de narration incomplet")
        rate, samples = _read_pcm16_mono(segment.audio_path)
        samples = _resample(samples, rate, TIMELINE_SAMPLE_RATE)
        target = round(segment.frame_duration * TIMELINE_SAMPLE_RATE)
        if len(samples) > target:
            samples = samples[:target]
        timeline.extend(samples)
        timeline.extend(array("h", bytes(2 * (target - len(samples)))))
    # Marge de niveau (Piper normalise près de 0 dB ; Kokoro est déjà
    # normalisé à −1 dB par segment) et stéréo pour les plateformes,
    # même signal sur les deux canaux.
    level = 1.0 if plan.engine == "kokoro" else 0.9
    stereo = array("h", bytes(4 * len(timeline)))
    for i, sample in enumerate(timeline):
        scaled = round(sample * level)
        stereo[2 * i] = scaled
        stereo[2 * i + 1] = scaled
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(TIMELINE_SAMPLE_RATE)
        wav.writeframes(stereo.tobytes())
    return out_path
