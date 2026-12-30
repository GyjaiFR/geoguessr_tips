"""Synthèse vocale locale (Piper) et plan de narration synchronisé.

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
monétisées. Kokoro (Apache-2.0) reste une alternative crédible, plus lourde
à installer ; Piper suffit pour des voix off courtes et reproductibles.
"""

from __future__ import annotations

import hashlib
import json
import re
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


class TtsError(RuntimeError):
    pass


def resolve_voice_id(tip: Tip, override: str | None = None) -> str:
    if override:
        return override
    voice_id = DEFAULT_VOICE_BY_LANGUAGE.get(tip.language)
    if voice_id is None:
        raise TtsError(
            f"aucune voix par défaut vérifiée pour la langue "
            f"{tip.language!r} : choisis une voix avec --voice après avoir "
            f"vérifié sa licence (MODEL_CARD + chaîne d'entraînement), "
            f"ou rends avec --no-voice"
        )
    return voice_id


def default_length_scale(voice_id: str) -> float:
    info = VERIFIED_VOICES.get(voice_id)
    return info.length_scale if info is not None else 1.0


def voice_credit(voice_id: str) -> str:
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


def spoken_text(text: str, language: str) -> str:
    """Adapte un texte éditorial pour la synthèse vocale."""
    spoken = text.replace("—", ", ").replace("–", ", ")
    spoken = spoken.replace('"', "").replace("«", "").replace("»", "")
    spoken = spoken.replace("+", " plus ")
    spoken = spoken.replace("/", " ou " if language == "fr" else " or ")
    spoken = re.sub(r"\s*:\s*", ", ", spoken)
    for pattern, replacement in _PRONUNCIATIONS.get(language, []):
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
                      length_scale: float) -> Path:
    payload = json.dumps(
        {
            "engine": "piper",
            "voice": voice_id,
            "text": spoken,
            "length_scale": length_scale,
            "sentence_silence": SENTENCE_SILENCE_SECONDS,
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
) -> NarrationPlan:
    """Synthétise chaque segment (cache par hash) et cale les durées."""
    plan = NarrationPlan(voice_id=voice_id, segments=segment_specs(tip))
    start = 0.0
    for segment in plan.segments:
        segment.spoken = spoken_text(segment.text, tip.language)
        audio_path = _audio_cache_path(
            cache_dir, voice_id, segment.spoken, length_scale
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
    # Marge de niveau (Piper normalise près de 0 dB) et stéréo pour les
    # plateformes, même signal sur les deux canaux.
    stereo = array("h", bytes(4 * len(timeline)))
    for i, sample in enumerate(timeline):
        scaled = round(sample * 0.9)
        stereo[2 * i] = scaled
        stereo[2 * i + 1] = scaled
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(TIMELINE_SAMPLE_RATE)
        wav.writeframes(stereo.tobytes())
    return out_path
