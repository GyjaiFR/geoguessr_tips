"""Validation « robot » optionnelle via le projet transverse atelier-commun.

Après la génération de la piste voix d'un rendu, si le vérificateur robot
d'atelier-commun est disponible, on score la piste, on affiche le score et
on enregistre le JSON à côté de la sortie (``voice.robot.json``). S'il est
absent (ou en erreur), le rendu est inchangé : message clair, aucun échec.

Découverte, dans l'ordre :
1. ``ATELIER_COMMUN_CMD`` : préfixe de commande explicite, invoqué comme
   ``<cmd> robot-check --audio <wav> --text <texte> --language <lang>``
   et devant imprimer un objet JSON sur stdout ;
2. ``ATELIER_COMMUN_HOME`` puis ``~/workspace/atelier-commun`` puis
   ``./atelier-commun`` / ``../atelier-commun`` : on y cherche d'abord un
   paquet Python importable ``atelier_commun`` exposant
   ``atelier_commun.robot_check.scorer(audio, texte, langue) -> dict``
   (interface réelle d'atelier-commun ; alias ``score_audio`` /
   ``score_voice`` / ``robot_score`` / ``check_voice`` acceptés), sinon
   un exécutable
   ``atelier-commun`` / ``robot-check`` / ``voice-robot-check`` dans
   ``.venv/bin/``, ``bin/`` ou à la racine, invoqué comme au point 1
   (sans le sous-verbe ``robot-check`` si l'exécutable s'appelle déjà
   ``robot-check`` / ``voice-robot-check``) ;
3. ``atelier-commun`` / ``robot-check`` dans le PATH.

Le JSON de score est conservé tel quel ; l'affichage cherche un score
numérique sous ``score`` / ``robot_score`` / ``composite_score`` /
``overall_score`` / ``overall`` (éventuellement imbriqué sous ``result``).
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ENV_CMD = "ATELIER_COMMUN_CMD"
ENV_HOME = "ATELIER_COMMUN_HOME"
_CLI_NAMES = ("atelier-commun", "robot-check", "voice-robot-check")
_SCORE_KEYS = ("score", "robot_score", "composite_score",
               "overall_score", "overall")


def _candidate_homes() -> list[Path]:
    homes: list[Path] = []
    env_home = os.environ.get(ENV_HOME)
    if env_home:
        # Chemin explicite : il fait foi, pas de repli silencieux ailleurs.
        return [Path(env_home).expanduser()]
    homes.append(Path.home() / "workspace" / "atelier-commun")
    homes.append(Path.cwd() / "atelier-commun")
    homes.append(Path.cwd().parent / "atelier-commun")
    seen: list[Path] = []
    for home in homes:
        if home not in seen:
            seen.append(home)
    return seen


def _cli_command(executable: str | Path) -> list[str]:
    name = Path(executable).name
    command = [str(executable)]
    if name == "atelier-commun":
        command.append("robot-check")
    return command


def _find_cli() -> list[str] | None:
    env_cmd = os.environ.get(ENV_CMD)
    if env_cmd:
        parts = shlex.split(env_cmd)
        if parts:
            # Préfixe explicite : on ajoute le sous-verbe sauf s'il y est.
            if "robot-check" not in parts:
                parts.append("robot-check")
            return parts
    for home in _candidate_homes():
        if not home.is_dir():
            continue
        for sub in (".venv/bin", "bin", "."):
            for name in _CLI_NAMES:
                candidate = home / sub / name
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return _cli_command(candidate)
    for name in _CLI_NAMES:
        found = shutil.which(name)
        if found:
            return _cli_command(found)
    return None


def _find_python_scorer():
    """Fonction de score importable depuis un atelier-commun local."""
    for home in _candidate_homes():
        if not home.is_dir():
            continue
        for root in (home / "src", home):
            if not (root / "atelier_commun").is_dir():
                continue
            added = str(root) not in sys.path
            if added:
                sys.path.insert(0, str(root))
            try:
                for module_name in ("atelier_commun.robot_check",
                                    "atelier_commun",
                                    "atelier_commun.robot",
                                    "atelier_commun.voice"):
                    try:
                        module = importlib.import_module(module_name)
                    except ImportError:
                        continue
                    for func_name in ("scorer", "score_audio",
                                      "score_voice", "robot_score",
                                      "check_voice"):
                        func = getattr(module, func_name, None)
                        if callable(func):
                            return func
            finally:
                if added:
                    sys.path.remove(str(root))
    return None


def extract_score(result: dict) -> float | None:
    for container in (result, result.get("result") or {}):
        if isinstance(container, dict):
            for key in _SCORE_KEYS:
                value = container.get(key)
                if isinstance(value, (int, float)):
                    return float(value)
    return None


def score_voice_track(audio_path: Path, text: str, language: str,
                      out_json: Path) -> dict | None:
    """Score la piste voix si atelier-commun est disponible.

    Retourne le dict de score (et écrit ``out_json``), ou None si le
    vérificateur est absent/en erreur — dans ce cas un message clair est
    imprimé et le rendu n'est pas affecté.
    """
    result: dict | None = None
    source = None
    try:
        # Commande explicite prioritaire sur la découverte par import.
        scorer = None if os.environ.get(ENV_CMD) else _find_python_scorer()
        if scorer is not None:
            source = "atelier-commun (import Python)"
            kwargs = {}
            params = inspect.signature(scorer).parameters
            if "asr" in params:
                # Intelligibilité ASR si dispo, sans téléchargement
                # silencieux de modèle Whisper.
                kwargs["asr"] = True
                if "whisper_local_only" in params:
                    kwargs["whisper_local_only"] = True
            result = scorer(str(audio_path), text, language, **kwargs)
        else:
            command = _find_cli()
            if command is not None:
                source = "atelier-commun (CLI : " + " ".join(command) + ")"
                completed = subprocess.run(
                    command + ["--audio", str(audio_path),
                               "--text", text,
                               "--language", language],
                    capture_output=True, text=True, timeout=600)
                if completed.returncode != 0:
                    raise RuntimeError(
                        f"code {completed.returncode} : "
                        f"{completed.stderr.strip()[:300]}")
                result = json.loads(completed.stdout)
    except Exception as exc:  # validation optionnelle : jamais bloquante
        print(f"⚠️  Vérificateur robot atelier-commun en erreur ({exc}) : "
              f"rendu inchangé, score non enregistré.")
        return None
    if result is None:
        print("ℹ️  Vérificateur robot atelier-commun absent "
              f"({ENV_HOME} / ~/workspace/atelier-commun / PATH) : "
              "piste voix non scorée, rendu inchangé.")
        return None
    if not isinstance(result, dict):
        result = {"result": result}
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    score = extract_score(result)
    if score is not None:
        print(f"Score robot ({source}) : {score:g}/100 → {out_json}")
    else:
        print(f"Score robot ({source}) enregistré → {out_json} "
              f"(pas de champ score numérique reconnu)")
    return result
