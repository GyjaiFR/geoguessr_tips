"""CLI : list, validate, render, attributions."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .models import build_description, load_tips, validate
from .render import download_images, render_frames
from .subtitles import (
    burned_subtitle_text,
    cues_estimated,
    cues_from_plan,
    write_subtitles,
)
from .tts import (
    DEFAULT_PAUSE_SECONDS,
    PiperEngine,
    TtsError,
    build_narration,
    build_timeline_wav,
    default_length_scale,
    download_voice,
    resolve_voice_id,
    voice_credit,
)
from .video import FfmpegMissing, assemble_video

DEFAULT_DATA = Path("data/tips.json")


def _add_data_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA,
                        help="chemin vers tips.json (défaut : data/tips.json)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="geoguessr-tips",
        description="Génération de vidéos quotidiennes de tips GeoGuessr",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="lister les tips")
    _add_data_arg(p_list)

    p_validate = sub.add_parser("validate", help="valider data/tips.json")
    _add_data_arg(p_validate)

    p_render = sub.add_parser("render", help="rendre les frames (+ vidéo) d'un tip")
    p_render.add_argument("tip_id")
    _add_data_arg(p_render)
    p_render.add_argument("--out", type=Path, default=None,
                          help="dossier de sortie (défaut : output/<tip-id>)")
    p_render.add_argument("--cache", type=Path, default=Path("cache"),
                          help="cache local images/voix (défaut : cache/)")
    p_render.add_argument("--download-images", action="store_true",
                          help="télécharger explicitement les images sourcées "
                               "dans le cache local avant le rendu")
    p_render.add_argument("--frames-only", action="store_true",
                          help="ne générer que les frames PNG (+ audio/SRT), "
                               "pas la vidéo")
    p_render.add_argument("--no-voice", action="store_true",
                          help="sans voix : durées estimées, audio silencieux "
                               "(comportement historique)")
    p_render.add_argument("--voice", default=None,
                          help="voix Piper (défaut selon la langue du tip : "
                               "en_US-ljspeech-medium / fr_FR-siwis-medium, "
                               "licences commerciales vérifiées)")
    p_render.add_argument("--download-voices", action="store_true",
                          help="télécharger explicitement le modèle de voix "
                               "dans cache/tts/voices/ avant le rendu")
    p_render.add_argument("--length-scale", type=float, default=None,
                          help="vitesse de la voix Piper (>1 plus lent ; "
                               "défaut posé selon la voix)")
    p_render.add_argument("--pause", type=float, default=DEFAULT_PAUSE_SECONDS,
                          help="pause après chaque segment parlé, en secondes")

    p_attr = sub.add_parser("attributions",
                            help="texte de description avec crédits et licences")
    p_attr.add_argument("tip_id")
    _add_data_arg(p_attr)
    p_attr.add_argument("--voice", default=None,
                        help="voix Piper utilisée (défaut selon la langue)")
    p_attr.add_argument("--no-voice", action="store_true",
                        help="ne pas inclure le crédit de la voix")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        data = load_tips(args.data)
    except FileNotFoundError:
        print(f"Fichier introuvable : {args.data}", file=sys.stderr)
        return 2

    if args.command == "list":
        for tip in data.tips:
            print(f"{tip.id}\t[{tip.format}]\t{tip.language}\t{tip.title}")
        return 0

    if args.command == "validate":
        report = validate(data)
        for warning in report.warnings:
            print(f"⚠️  {warning}")
        for error in report.errors:
            print(f"❌ {error}")
        if report.ok:
            print(f"✅ {len(data.tips)} tip(s) valide(s), "
                  f"{len(report.warnings)} avertissement(s)")
            return 0
        print(f"{len(report.errors)} erreur(s)", file=sys.stderr)
        return 1

    try:
        tip = data.find(args.tip_id)
    except KeyError as exc:
        print(exc.args[0], file=sys.stderr)
        return 2

    if args.command == "attributions":
        credit = None
        if not args.no_voice:
            try:
                credit = voice_credit(resolve_voice_id(tip, args.voice))
            except TtsError:
                credit = None
        print(build_description(tip, voice_credit=credit), end="")
        return 0

    if args.command == "render":
        out_dir = args.out or Path("output") / tip.id
        if args.download_images:
            downloaded = download_images(tip, args.cache)
            print(f"{len(downloaded)} image(s) dans le cache {args.cache / tip.id}")

        audio_path = None
        if args.no_voice:
            frames = render_frames(tip, out_dir, args.cache)
            primary, english = cues_estimated(tip)
        else:
            try:
                voice_id = resolve_voice_id(tip, args.voice)
                if args.download_voices:
                    model = download_voice(voice_id, args.cache)
                    print(f"Voix {voice_id} dans le cache : {model}")
                length_scale = (
                    args.length_scale
                    if args.length_scale is not None
                    else default_length_scale(voice_id)
                )
                engine = PiperEngine(args.cache, length_scale=length_scale)
                plan = build_narration(
                    tip, engine, voice_id, args.cache,
                    pause_seconds=args.pause,
                    length_scale=length_scale,
                )
            except TtsError as exc:
                print(f"❌ {exc}", file=sys.stderr)
                return 1
            subtitle_texts = [
                burned_subtitle_text(tip, s.text, s.subtitle_en)
                for s in plan.segments
            ]
            frames = render_frames(
                tip, out_dir, args.cache,
                durations=plan.frame_durations,
                subtitle_texts=subtitle_texts,
                voiced=True,
            )
            audio_path = build_timeline_wav(plan, out_dir / "voice.wav")
            primary, english = cues_from_plan(tip, plan)
            print(f"Voix : {voice_id} (Piper, local)")

        srt_paths = write_subtitles(tip, out_dir, primary, english)
        total = sum(f.duration for f in frames)
        print(f"{len(frames)} frame(s) dans {out_dir} "
              f"(durée totale : {total:.1f}s)")
        for frame in frames:
            print(f"  {frame.path.name}\t{frame.duration:.1f}s\t{frame.label}")
        for srt_path in srt_paths:
            print(f"Sous-titres : {srt_path}")
        if audio_path is not None:
            print(f"Piste voix : {audio_path}")
        if args.frames_only:
            return 0
        video_path = out_dir / f"{tip.id}.mp4"
        try:
            assemble_video(frames, video_path, audio_path=audio_path)
        except FfmpegMissing as exc:
            print(f"⚠️  {exc}", file=sys.stderr)
            return 1
        print(f"Vidéo : {video_path}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
