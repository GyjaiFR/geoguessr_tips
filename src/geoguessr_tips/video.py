"""Assemblage vidéo via ffmpeg (frames fixes + piste voix ou silence)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .render import Frame


class FfmpegMissing(RuntimeError):
    pass


def assemble_video(frames: list[Frame], out_path: Path, fps: int = 30,
                   audio_path: Path | None = None) -> Path:
    """Assemble les frames en MP4 vertical. Lève FfmpegMissing si absent.

    Chaque frame est une entrée ``-loop 1 -t <durée>`` et le filtre concat
    les enchaîne : la durée totale est exactement la somme des durées.
    ``audio_path`` est la piste voix complète (segments + pauses) ; sans
    elle, une piste silencieuse de même durée est générée (mode --no-voice).
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise FfmpegMissing(
            "ffmpeg introuvable dans le PATH : installe-le ou utilise --frames-only"
        )
    if not frames:
        raise ValueError("aucune frame à assembler")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    total_duration = sum(f.duration for f in frames)

    cmd: list[str] = [ffmpeg, "-y"]
    for frame in frames:
        cmd += ["-loop", "1", "-t", f"{frame.duration:.3f}", "-i", str(frame.path)]
    if audio_path is not None:
        cmd += ["-i", str(audio_path)]
    else:
        cmd += [
            "-f", "lavfi", "-t", f"{total_duration:.3f}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        ]
    filters = []
    for i in range(len(frames)):
        filters.append(f"[{i}:v]fps={fps},format=yuv420p,setsar=1[v{i}]")
    concat_inputs = "".join(f"[v{i}]" for i in range(len(frames)))
    filters.append(f"{concat_inputs}concat=n={len(frames)}:v=1:a=0[vout]")
    filters.append(
        f"[{len(frames)}:a]aresample=44100,apad,atrim=0:{total_duration:.3f},"
        f"asetpts=N/SR/TB[aout]"
    )
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-shortest",
        "-movflags", "+faststart",
        str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg a échoué :\n{result.stderr[-2000:]}")
    return out_path
