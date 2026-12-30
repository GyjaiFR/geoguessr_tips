"""Synthèse vocale locale (Kokoro anglais / Piper) et narration synchronisée.

Moteur par défaut depuis le casting du 2026-12-30 : **Kokoro-82M**
(hexgrad, poids et voix **Apache-2.0**), voix anglaise ``af_heart`` en
version lente (``speed`` 0,85), choisie à l'écoute par Jean-Guy. Mise en
œuvre identique à l'échantillon validé : modèle ONNX multi-langue
``kokoro-multi-lang-v1_0`` exécuté par sherpa-onnx (CPU, sans torch),
phonémisation espeak via ``piper_phonemize`` (repli : le phonémiseur
espeak-ng de piper-tts, même bibliothèque, si ``piper_phonemize`` n'est
pas installé — il n'est pas publié sur PyPI), phrases synthétisées
séparément avec pauses explicites de 0,4–0,6 s aux ponctuations,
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
import json
import re
import tarfile
import urllib.request
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .models import Tip

PIPER_VOICES_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
_VOICE_PATTERN = re.compile(
    r"^(?P<family>[^-]+)_(?P<region>[^-]+)-(?P<name>[^-]+)-(?P<quality>.+)$"
)

# Pause de respiration après chaque segment parlé (scène, récap, CTA).
DEFAULT_PAUSE_SECONDS = 0.35
# Kokoro : pause après chaque segment (le casting validé enchaînait les
# phrases avec 0,4–0,6 s ; 0,5 s entre segments, pauses internes idem).
KOKORO_PAUSE_SECONDS = 0.5
KOKORO_DEFAULT_SPEED = 0.85  # version « lente » retenue au casting
KOKORO_PEAK = 0.89  # normalisation crête −1 dB, comme l'échantillon
KOKORO_MODEL_NAME = "kokoro-multi-lang-v1_0"
KOKORO_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
    "kokoro-multi-lang-v1_0.tar.bz2"
)
SENTENCE_SILENCE_SECONDS = 0.12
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
    """Pause après une phrase, 0,4–0,6 s comme l'échantillon validé :
    question/exclamation 0,6 s, phrase très courte (réponse) 0,45 s,
    sinon 0,5 s."""
    stripped = sentence.rstrip()
    if stripped.endswith(("?", "!")):
        return 0.6
    if len(stripped.split()) <= 2:
        return 0.45
    return 0.5


# --------------------------------------------------------------------------
# Moteur de synthèse (interface minimale, simulable dans les tests)
# --------------------------------------------------------------------------

class SpeechEngine(Protocol):
    def synthesize(self, text: str, voice_id: str, out_path: Path) -> float:
        """Écrit un WAV PCM 16 bits mono, retourne sa durée en secondes."""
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

    def synthesize(self, text: str, voice_id: str, out_path: Path) -> float:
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


class KokoroEngine:
    """Kokoro-82M ONNX via sherpa-onnx, prosodie du casting validé :
    phrases synthétisées séparément, pauses explicites 0,4–0,6 s,
    ``speed`` 0,85 par défaut (version lente), crête normalisée à −1 dB.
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

    def synthesize(self, text: str, voice_id: str, out_path: Path) -> float:
        import sherpa_onnx

        info = KOKORO_VOICES.get(voice_id)
        if info is None:
            raise TtsError(
                f"voix Kokoro inconnue : {voice_id!r} (connues : "
                f"{', '.join(sorted(KOKORO_VOICES))})")
        tts = self._load()
        sample_rate = tts.sample_rate
        samples: list[float] = []
        sentences = split_sentences(text) or [text]
        for index, sentence in enumerate(sentences):
            phonemes = _phonemize_espeak(sentence, info.espeak_voice)
            gen = sherpa_onnx.GenerationConfig()
            gen.sid = info.sid
            gen.speed = self.speed
            gen.phoneme_codepoints = [
                [ord(c) for c in "".join(sentence_phonemes)]
                for sentence_phonemes in phonemes
            ]
            audio = tts.generate("", gen)
            samples.extend(float(x) for x in audio.samples)
            if index < len(sentences) - 1:
                samples.extend(
                    [0.0] * round(sample_rate * sentence_pause(sentence)))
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
    segments.append(NarrationSegment(
        kind="recap",
        frame_index=len(tip.scenes),
        text=tip.recap,
        subtitle_en=tip.recap_subtitle_en,
    ))
    segments.append(NarrationSegment(
        kind="cta",
        frame_index=len(tip.scenes) + 1,
        text=tip.cta,
        subtitle_en=tip.cta_subtitle_en,
    ))
    return segments


def _audio_cache_path(cache_dir: Path, voice_id: str, spoken: str,
                      length_scale: float, engine: str = "piper",
                      speed: float = KOKORO_DEFAULT_SPEED) -> Path:
    payload = json.dumps(
        {
            "engine": engine,
            "voice": voice_id,
            "text": spoken,
            "length_scale": length_scale if engine == "piper" else None,
            "speed": speed if engine == "kokoro" else None,
            "sentence_silence": (
                SENTENCE_SILENCE_SECONDS if engine == "piper" else None),
            "prosody": "phrases+pauses-0.4-0.6" if engine == "kokoro" else None,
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
    pause_seconds: float = DEFAULT_PAUSE_SECONDS,
    length_scale: float = 1.0,
    engine_name: str = "piper",
    speed: float = KOKORO_DEFAULT_SPEED,
) -> NarrationPlan:
    """Synthétise chaque segment (cache par hash) et cale les durées."""
    plan = NarrationPlan(voice_id=voice_id, engine=engine_name,
                         segments=segment_specs(tip))
    start = 0.0
    for segment in plan.segments:
        segment.spoken = spoken_text(segment.text, tip.language,
                                     engine=engine_name)
        audio_path = _audio_cache_path(
            cache_dir, voice_id, segment.spoken, length_scale,
            engine=engine_name, speed=speed
        )
        if audio_path.is_file():
            duration = wav_duration(audio_path)
        else:
            duration = engine.synthesize(segment.spoken, voice_id, audio_path)
        segment.audio_path = audio_path
        segment.audio_duration = duration
        segment.frame_duration = duration + pause_seconds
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
