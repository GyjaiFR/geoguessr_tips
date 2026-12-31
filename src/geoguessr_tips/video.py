"""Assemblage vidéo via ffmpeg (frames fixes + piste voix ou silence).

Mixage musique optionnel : une piste de fond peut être ajoutée très
légèrement sous la voix (niveau mesuré en dB sous le niveau moyen de la
voix, fondu d'entrée/sortie, boucle si la piste est trop courte), sans
changer ni la piste voix ni les timings des frames.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .render import Frame


class FfmpegMissing(RuntimeError):
    pass


@dataclass(frozen=True)
class MusicMix:
    """Réglages du fond musical sous la voix.

    ``under_voice_db`` : écart visé entre le niveau moyen (volumedetect)
    de la voix et celui de l'extrait musical, en dB. 23 dB par défaut = fond très
    léger, présent dans les pauses sans concurrencer la voix
    (niveau validé à l’écoute par Jean-Guy le 2026-12-30, après un
    test à 20 dB jugé « un poil » trop présent).
    ``start_seconds`` : point de départ dans la piste (extrait représentatif).
    """

    path: Path
    under_voice_db: float = 23.0
    start_seconds: float = 5.0
    fade_in_seconds: float = 1.0
    fade_out_seconds: float = 2.0
    credit: str | None = None

    def __post_init__(self) -> None:
        # Garde-fou (incident du 2026-12-31) : « -23 dB sous la voix »
        # se dit under_voice_db=23 (écart positif). Passer -23 plaçait
        # la musique 23 dB AU-DESSUS de la voix (gain +16 dB au lieu
        # de -30 dB) : on refuse toute valeur négative ou nulle.
        if self.under_voice_db <= 0:
            raise ValueError(
                "under_voice_db doit être un écart positif en dB sous "
                f"la voix (défaut 23), reçu {self.under_voice_db} : "
                "pour « -23 dB sous la voix », passer 23, pas -23"
            )


def _ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise FfmpegMissing(
            "ffmpeg introuvable dans le PATH : installe-le ou utilise --frames-only"
        )
    return ffmpeg


def mean_volume_db(path: Path, start: float = 0.0,
                   duration: float | None = None) -> float:
    """Niveau moyen d'un fichier audio (ffmpeg volumedetect), en dBFS."""
    cmd = [_ffmpeg(), "-v", "info"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    if duration is not None:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-i", str(path), "-af", "volumedetect", "-f", "null", "-"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    match = re.search(r"mean_volume:\s*(-?[\d.]+) dB", result.stderr)
    if result.returncode != 0 or match is None:
        raise RuntimeError(
            f"mesure du niveau impossible pour {path} :\n"
            f"{result.stderr[-1000:]}"
        )
    return float(match.group(1))


def music_gain_db(voice_mean_db: float, music_mean_db: float,
                  under_voice_db: float) -> float:
    """Gain à appliquer à la musique pour la placer sous la voix."""
    return voice_mean_db - under_voice_db - music_mean_db


def assemble_video(frames: list[Frame], out_path: Path, fps: int = 30,
                   audio_path: Path | None = None,
                   music: MusicMix | None = None) -> Path:
    """Assemble les frames en MP4 vertical. Lève FfmpegMissing si absent.

    Les frames passent par le démuxeur concat (une seule entrée,
    durées par frame) : l'ancien schéma — une entrée ``-loop 1`` par
    frame + filtre concat — explosait la mémoire dès ~270 sous-frames
    d'ouverture à 30 fps (OOM constaté le 2026-12-31). La durée
    totale reste la somme des durées des frames.
    ``audio_path`` est la piste voix complète (segments + pauses) ; sans
    elle, une piste silencieuse de même durée est générée (mode --no-voice).
    ``music`` ajoute un fond musical mesuré sous la voix (ou sous le
    silence, auquel cas le niveau de référence est -18 dBFS, niveau moyen
    typique de nos pistes voix) ; timings et piste voix inchangés.
    """
    ffmpeg = _ffmpeg()
    if not frames:
        raise ValueError("aucune frame à assembler")
    if music is not None and not music.path.is_file():
        raise FileNotFoundError(f"musique introuvable : {music.path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    total_duration = sum(f.duration for f in frames)

    # Liste concat : chemins absolus, durée par frame, dernière
    # frame répétée (sinon sa durée est ignorée par le démuxeur).
    def _concat_line(path: Path) -> str:
        escaped = str(path.resolve()).replace("'", "'\\''")
        return f"file '{escaped}'\n"

    with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8") as listing:
        for frame in frames:
            listing.write(_concat_line(frame.path))
            listing.write(f"duration {frame.duration:.6f}\n")
        listing.write(_concat_line(frames[-1].path))
        list_path = Path(listing.name)
    cmd: list[str] = [ffmpeg, "-y", "-f", "concat", "-safe", "0",
                      "-i", str(list_path)]
    if audio_path is not None:
        cmd += ["-i", str(audio_path)]
    else:
        cmd += [
            "-f", "lavfi", "-t", f"{total_duration:.3f}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        ]
    voice_index = 1
    filters = [f"[0:v]fps={fps},format=yuv420p,setsar=1[vout]"]
    filters.append(
        f"[{voice_index}:a]aresample=44100,apad,atrim=0:{total_duration:.3f},"
        f"asetpts=N/SR/TB[voice]"
    )
    if music is None:
        filters.append("[voice]anull[aout]")
    else:
        voice_mean = (mean_volume_db(audio_path)
                      if audio_path is not None else -18.0)
        music_mean = mean_volume_db(music.path, start=music.start_seconds,
                                    duration=total_duration)
        gain = music_gain_db(voice_mean, music_mean, music.under_voice_db)
        fade_out_start = max(0.0, total_duration - music.fade_out_seconds)
        # -stream_loop -1 avant -i : boucle si la piste est plus courte
        # que la vidéo ; atrim borne ensuite à la durée exacte.
        cmd += ["-stream_loop", "-1", "-ss", f"{music.start_seconds:.3f}",
                "-i", str(music.path)]
        music_index = voice_index + 1
        filters.append(
            f"[{music_index}:a]aresample=44100,"
            f"atrim=0:{total_duration:.3f},asetpts=N/SR/TB,"
            f"volume={gain:.2f}dB,"
            f"afade=t=in:st=0:d={music.fade_in_seconds:.3f},"
            f"afade=t=out:st={fade_out_start:.3f}:"
            f"d={music.fade_out_seconds:.3f}[music]"
        )
        # normalize=0 : la voix garde exactement son niveau d'origine.
        filters.append(
            "[voice][music]amix=inputs=2:duration=first:"
            "dropout_transition=0:normalize=0[aout]"
        )
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-shortest",
        "-movflags", "+faststart",
        str(out_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    finally:
        list_path.unlink(missing_ok=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg a échoué :\n{result.stderr[-2000:]}")
    return out_path
