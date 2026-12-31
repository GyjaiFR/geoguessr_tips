"""CLI : list, validate, render, attributions."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .models import (
    build_description,
    load_tips,
    load_visual_library,
    validate,
    validate_visual_library,
)
from .graphics import download_flags, roulette_pool
from .render import download_images, render_frames
from .subtitles import (
    burned_subtitle_text,
    cues_estimated,
    cues_from_plan,
    write_subtitles,
)
from .robot import score_voice_track
from .tts import (
    DEFAULT_PAUSE_POLICY,
    KOKORO_DEFAULT_SPEED,
    NO_PAUSE_VARIATION,
    KokoroEngine,
    PiperEngine,
    TtsError,
    build_narration,
    build_timeline_wav,
    default_length_scale,
    download_kokoro,
    download_voice,
    resolve_engine_voice,
    voice_credit,
)
from .video import FfmpegMissing, MusicMix, assemble_video

DEFAULT_DATA = Path("data")

# Musique de fond par défaut, appliquée à TOUS les rendus sans option
# manuelle (décision Jean-Guy, incident du 2026-12-31 : deux pilotes
# rendus avec --music-under-voice-db -23 au lieu du défaut 23, musique
# 23 dB au-dessus de la voix). « Wallpaper » Kevin MacLeod, CC BY 4.0,
# vit dans le cache local (jamais commitée). --no-music pour s'en
# passer, --music <fichier> pour une autre piste.
DEFAULT_MUSIC_RELATIVE = Path("music") / "wallpaper.mp3"
DEFAULT_MUSIC_CREDIT = (
    '"Wallpaper" Kevin MacLeod (incompetech.com) / '
    "Licensed under Creative Commons: By Attribution 4.0 / "
    "https://creativecommons.org/licenses/by/4.0/"
)
DEFAULT_MUSIC_UNDER_VOICE_DB = 23.0


def resolve_music(args: argparse.Namespace) -> MusicMix | None:
    """Musique du rendu : défaut automatique, sauf --no-music.

    Sans --music, la piste par défaut du cache est utilisée à
    23 dB sous la voix. Si elle est absente du cache, on rend sans
    musique avec un avertissement clair plutôt que d'échouer.
    """
    if getattr(args, "no_music", False):
        return None
    if args.music is not None:
        return MusicMix(
            path=args.music,
            under_voice_db=args.music_under_voice_db,
            start_seconds=args.music_start,
            credit=args.music_credit,
        )
    default_path = args.cache / DEFAULT_MUSIC_RELATIVE
    if not default_path.is_file():
        print(f"⚠️  Musique par défaut introuvable ({default_path}) : "
              "rendu sans musique. Déposer la piste dans le cache ou "
              "passer --music <fichier>.", file=sys.stderr)
        return None
    return MusicMix(
        path=default_path,
        under_voice_db=args.music_under_voice_db,
        start_seconds=args.music_start,
        credit=args.music_credit or DEFAULT_MUSIC_CREDIT,
    )


def _positive_db(value: str) -> float:
    """Écart musique/voix : positif. -23 est l'erreur classique."""
    try:
        db = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"nombre attendu : {value!r}")
    if db <= 0:
        raise argparse.ArgumentTypeError(
            "écart positif en dB sous la voix (défaut 23) : "
            f"pour « -23 dB sous la voix », passer 23, pas {value}"
        )
    return db


def _add_data_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA,
                        help="dossier de données (défaut : data/, un sous-dossier "
                        "par type de contenu ; ancien fichier tips.json "
                        "accepté)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="geoguessr-tips",
        description="Génération de vidéos quotidiennes de tips GeoGuessr",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="lister les tips")
    _add_data_arg(p_list)

    p_validate = sub.add_parser("validate", help="valider les données")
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
    p_render.add_argument("--download-flags", action="store_true",
                          help="télécharger explicitement les drapeaux "
                               "officiels flag-icons (MIT, SVG 4:3) dans "
                               "cache/flags/ avant le rendu")
    p_render.add_argument("--frames-only", action="store_true",
                          help="ne générer que les frames PNG (+ audio/SRT), "
                               "pas la vidéo")
    p_render.add_argument("--no-voice", action="store_true",
                          help="sans voix : durées estimées, audio silencieux "
                               "(comportement historique)")
    p_render.add_argument("--engine", choices=("kokoro", "piper"),
                          default=None,
                          help="moteur TTS (défaut : kokoro en anglais, "
                               "piper en français — voix FR à recaster)")
    p_render.add_argument("--voice", default=None,
                          help="voix (défaut : af_heart Kokoro en anglais, "
                               "fr_FR-siwis-medium Piper en français ; "
                               "licences commerciales vérifiées)")
    p_render.add_argument("--download-voices", action="store_true",
                          help="télécharger explicitement le modèle de voix "
                               "dans cache/ avant le rendu (Kokoro ~350 Mo, "
                               "Piper ~60 Mo)")
    p_render.add_argument("--speed", type=float, default=KOKORO_DEFAULT_SPEED,
                          help="vitesse Kokoro (<1 plus lent ; défaut "
                               "0.90, af_heart verrouillée au casting)")
    p_render.add_argument("--length-scale", type=float, default=None,
                          help="vitesse de la voix Piper (>1 plus lent ; "
                               "défaut posé selon la voix)")
    p_render.add_argument("--pause", type=float, default=None,
                          help="pause fixe après chaque segment parlé, "
                               "en secondes (défaut : pauses variées "
                               "dans les plages humaines)")
    p_render.add_argument("--no-pause-variation", action="store_true",
                          help="pauses fixes historiques au lieu des "
                               "pauses variées (plages humaines, "
                               "CV >= 0.30)")
    p_render.add_argument("--pause-seed", default=None,
                          help="graine des pauses variées "
                               "(défaut : identifiant du tip, "
                               "rendu reproductible)")
    p_render.add_argument("--music", type=Path, default=None,
                          help="piste de fond musical (fichier local, "
                               "licence commerciale vérifiée ; jamais "
                               "commitée, vit dans cache/). Sans cette "
                               "option, la piste par défaut "
                               "cache/music/wallpaper.mp3 est appliquée "
                               "automatiquement à tous les rendus")
    p_render.add_argument("--no-music", action="store_true",
                          help="rendre sans musique de fond "
                               "(par défaut : Wallpaper à 23 dB "
                               "sous la voix, sans option manuelle)")
    p_render.add_argument("--music-under-voice-db", type=_positive_db,
                          default=DEFAULT_MUSIC_UNDER_VOICE_DB,
                          help="écart positif de la musique sous la "
                               "voix, en dB (défaut 23, fond très "
                               "léger, validé à l’écoute ; passer 23 "
                               "pour « -23 dB sous la voix », pas -23)")
    p_render.add_argument("--music-start", type=float, default=5.0,
                          help="départ dans la piste musique, en "
                               "secondes (défaut 5)")
    p_render.add_argument("--music-credit", default=None,
                          help="crédit musique pour la description "
                               "(attribution licence, ex. CC BY)")
    p_render.add_argument("--video-name", default=None,
                          help="nom du fichier vidéo de sortie "
                               "(défaut : <tip-id>.mp4)")
    p_render.add_argument("--no-robot-check", action="store_true",
                          help="ne pas scorer la piste voix avec le "
                               "vérificateur robot atelier-commun "
                               "(optionnel, auto-découvert par défaut)")

    p_attr = sub.add_parser("attributions",
                            help="texte de description avec crédits et licences")
    p_attr.add_argument("tip_id")
    _add_data_arg(p_attr)
    p_attr.add_argument("--engine", choices=("kokoro", "piper"),
                        default=None,
                        help="moteur TTS utilisé (défaut selon la langue)")
    p_attr.add_argument("--voice", default=None,
                        help="voix utilisée (défaut selon la langue)")
    p_attr.add_argument("--no-voice", action="store_true",
                        help="ne pas inclure le crédit de la voix")
    p_attr.add_argument("--music-credit", default=None,
                        help="crédit musique à inclure dans la "
                             "description (attribution licence ; "
                             "défaut : crédit Wallpaper, musique "
                             "appliquée par défaut aux rendus)")
    p_attr.add_argument("--no-music", action="store_true",
                        help="ne pas inclure le crédit musique "
                             "(rendu fait avec --no-music)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        data = load_tips(args.data)
    except FileNotFoundError:
        print(f"Données introuvables : {args.data}", file=sys.stderr)
        return 2

    if args.command == "list":
        for tip in data.tips:
            print(f"{tip.id}\t[{tip.format}]\t{tip.language}\t{tip.title}")
        return 0

    if args.command == "validate":
        report = validate(data)
        if args.data.is_dir():
            library_report = validate_visual_library(
                load_visual_library(args.data))
            report.errors.extend(library_report.errors)
            report.warnings.extend(library_report.warnings)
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
                engine_name, voice_id = resolve_engine_voice(
                    tip, args.engine, args.voice)
                credit = voice_credit(voice_id, engine_name)
            except TtsError:
                credit = None
        music_credit = None
        if not args.no_music:
            music_credit = args.music_credit or DEFAULT_MUSIC_CREDIT
        print(build_description(tip, voice_credit=credit,
                                music_credit=music_credit),
              end="")
        return 0

    if args.command == "render":
        out_dir = args.out or Path("output") / tip.id
        if args.download_images:
            downloaded = download_images(tip, args.cache)
            print(f"{len(downloaded)} image(s) dans le cache {args.cache / tip.id}")
        if args.download_flags:
            codes = sorted(set(tip.countries) | set(roulette_pool()))
            flags = download_flags(args.cache, codes)
            print(f"{len(flags)} drapeau(x) flag-icons (MIT) dans "
                  f"le cache {args.cache / 'flags'}")

        audio_path = None
        if args.no_voice:
            frames = render_frames(tip, out_dir, args.cache)
            primary, english = cues_estimated(tip)
        else:
            try:
                engine_name, voice_id = resolve_engine_voice(
                    tip, args.engine, args.voice)
                if args.download_voices:
                    if engine_name == "kokoro":
                        model = download_kokoro(args.cache)
                    else:
                        model = download_voice(voice_id, args.cache)
                    print(f"Modèle {engine_name}/{voice_id} dans le "
                          f"cache : {model}")
                length_scale = (
                    args.length_scale
                    if args.length_scale is not None
                    else default_length_scale(voice_id)
                )
                if engine_name == "kokoro":
                    engine = KokoroEngine(args.cache, speed=args.speed)
                else:
                    engine = PiperEngine(args.cache,
                                         length_scale=length_scale)
                plan = build_narration(
                    tip, engine, voice_id, args.cache,
                    pause_seconds=args.pause,
                    length_scale=length_scale,
                    engine_name=engine_name,
                    speed=args.speed,
                    pause_policy=(NO_PAUSE_VARIATION
                                  if args.no_pause_variation
                                  else DEFAULT_PAUSE_POLICY),
                    pause_seed=args.pause_seed,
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
            detail = (f"speed {args.speed}" if engine_name == "kokoro"
                      else "local")
            print(f"Voix : {voice_id} ({engine_name}, {detail})")
            if not args.no_robot_check:
                score_voice_track(
                    audio_path,
                    " ".join(s.spoken for s in plan.segments),
                    tip.language,
                    out_dir / "voice.robot.json")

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
        video_path = out_dir / (args.video_name or f"{tip.id}.mp4")
        music = resolve_music(args)
        if music is not None:
            print(f"Musique : {music.path} "
                  f"({music.under_voice_db:.0f} dB sous la voix)")
        try:
            assemble_video(frames, video_path, audio_path=audio_path,
                           music=music)
        except FfmpegMissing as exc:
            print(f"⚠️  {exc}", file=sys.stderr)
            return 1
        print(f"Vidéo : {video_path}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
