# Architecture — génération des vidéos GeoGuessr Tips

## Principe

Le code génère les vidéos, une par jour, à partir de données structurées.
Le contenu est 100 % original (voir la section droits du README) : les sites
de référence servent à apprendre et vérifier les faits, les images sont
sourcées avec une licence compatible avec la monétisation ou remplacées par
des visuels graphiques originaux.

## Pipeline

```
data/tips.json ──► validation ──► voix off par scène (Piper, local)
                                        │  durées calées sur l'audio réel
                    images sourcées ────┤ (cache local, téléchargement explicite)
                    visuels originaux ──┤
                                        ▼
                    frames PNG 1080x1920 (Pillow, sous-titres incrustés)
                                        ▼
                    assemblage MP4 (ffmpeg, piste voix) + fichiers .srt
                                        ▼
                    description + attributions (crédits/licences)
                                        ▼
                              publication (à venir)
```

## Implémenté (squelette v0.1)

- **Données** : `data/tips.json` — 4 exemples validés, un par format
  (`which_country`, `two_countries_mixed`, `game_elements`, `regions`),
  images sourcées Wikimedia Commons avec auteur/licence/attribution,
  alternatives graphiques notées quand aucune photo libre n'existe.
- **Chargement + validation** (`models.py`) : schéma, formats connus, règles
  de langue (formats 1–3 en anglais ; `regions` en langue locale avec
  sous-titres anglais), images sourcées avec licence commerciale ou
  alternative graphique présente, refus des licences NC/ND, avertissements
  pour les points à reconfirmer avant publication.
- **Rendu frames** (`render.py`) : une frame verticale 1080×1920 par scène
  + frame récap/CTA, fond coloré par format, titre, voix off en texte
  lisible, sous-titre anglais quand présent, badge réponse pour le format
  deux pays. Zone image, par priorité : visuel graphique original forcé,
  photo du cache local, visuel graphique de secours, placeholder indiquant
  le visuel attendu. Durées réparties au prorata des mots de la voix off.
- **Visuels graphiques originaux** (`graphics.py`) : 100 % générés en
  Pillow (sur-échantillonnage ×2), aucun asset tiers sauf le fond de carte
  France domaine public déjà sourcé.
  - Panneaux d'autoroute **SALIDA** (Espagne) / **SAÍDA** (Portugal),
    accent du Í en jaune, cerclé, avec pastille zoom.
  - **Enseigne fictive** française (« Boulangerie du Soleil », nom inventé)
    portant le numéro manifestement fictif « 04 00 00 00 00 », indicatif
    mis en évidence.
  - **Carte de France annotée 01–05** : le SVG domaine public du cache est
    rasterisé par un parseur de chemin minimal (M/L/C/Z, sans dépendance
    supplémentaire) ; zones indicatifs colorées, étiquettes code + nom,
    surlignage progressif selon la scène (`france_map_01_02_03` puis
    `france_map_04_05`). Sans le SVG en cache, repli sur un contour
    schématique original simplifié. Frontières de zones approximatives
    (pédagogiques, pas administratives) ; la Corse (04) n'est pas dans le
    fond sourcé.
  - Bonus : **comparaison plaques jaunes NL vs UK** en schéma original
    (avant/arrière), plaques de rue CALLE/RUA et écran partagé en secours
    si les photos sourcées ne sont pas dans le cache (la photo reste
    prioritaire quand elle y est).
- **Voix TTS** (`tts.py`) : synthèse locale Piper, un segment parlé par
  scène + récap + CTA, cache audio par hash texte+voix dans
  `cache/tts/audio/`, durées de frames calées sur l'audio réel + pause de
  respiration (0,35 s par défaut), piste voix complète assemblée en WAV
  44,1 kHz (`voice.wav` dans le dossier de sortie). Le texte parlé est
  adapté pour la prononciation (mots étrangers type calle/saída, indicatifs
  français épelés « zéro quatre », GeoGuessr → « Geo Guesser ») sans
  modifier le texte éditorial des sous-titres. Voir « Choix du moteur TTS »
  ci-dessous pour les licences.
- **Sous-titres synchronisés** (`subtitles.py` + `render.py`) : en mode
  voix, le gros texte de voix off est remplacé par un bandeau sous-titre
  sous la zone image, synchronisé scène par scène (anglais pour le format
  `regions`) ; le récap et le CTA deviennent deux frames distinctes, chacune
  sur son segment. Export `.srt` dans la langue du tip et `.en.srt` quand
  la traduction anglaise est requise, calés sur l'audio réel (ou sur les
  durées estimées en `--no-voice`).
- **Vidéo** (`video.py`) : assemblage ffmpeg (H.264, yuv420p, 30 fps,
  piste voix, ou piste silencieuse en `--no-voice`, faststart).
- **CLI** (`cli.py`) : `list`, `validate`, `render <tip-id>`
  (`--frames-only`, `--download-images` et `--download-voices` explicites,
  `--no-voice`, `--voice`, `--length-scale`, `--pause`, `--out`, `--cache`),
  `attributions <tip-id>` (description prête à publier avec crédits images
  et voix).
- **Tests** (`tests/`) : validation des 4 exemples réels, règles de langue
  et de licence, durées, attributions, génération et dimensions de chaque
  graphique, surlignage progressif de la carte, repli schématique sans SVG,
  dispatch par identifiant de visuel, rendu de frames en dossier temporaire,
  plan de narration et sous-titres avec moteur TTS simulé (aucun réseau ni
  modèle dans les tests), mode `--no-voice` inchangé.

Les images et modèles de voix téléchargés restent dans `cache/` (gitignoré)
et les sorties dans `output/` (gitignoré) : le repo ne contient ni images,
ni vidéos, ni modèles.

## Choix du moteur TTS (licences vérifiées le 2026-12-30)

Critère n°1 : licence claire pour des vidéos monétisées, voix anglaise et
française, reproductible en local.

- **Piper** (retenu) : moteur local OHF-Voice/piper1-gpl, **GPL-3.0-or-later**
  (le code du moteur ; nos vidéos ne redistribuent pas le moteur). Les voix
  ont leurs propres conditions, héritées de leurs données d'entraînement
  **et** de la voix de base dont elles sont dérivées. Le projet publie une
  liste officielle des voix dont toute la chaîne permet l'usage commercial
  (`docs/COMMERCIAL_USE.md` du repo Piper) ; nos voix par défaut en viennent :
  - anglais : `en_US-ljspeech-medium`, dataset **LJ Speech, domaine
    public**, entraîné de zéro — aucune attribution requise (crédit donné
    par transparence dans la description) ;
  - français : `fr_FR-siwis-medium`, dataset **SIWIS, CC BY 4.0**
    (Yamagishi et al., University of Edinburgh), dérivé de la base
    `hifi_tts_92` entraînée sur **Hi-Fi TTS (NVIDIA), CC BY 4.0** (lectrice
    92 : Cori Samuel) — attribution des deux datasets requise, incluse
    automatiquement par la commande `attributions`.
  - Piège évité : la voix Piper la plus connue, `en_US-lessac-medium`, et
    les anciennes copies de `fr_FR-siwis-medium` dérivent du corpus Lessac
    Blizzard 2013, **licence de recherche non commerciale**. Le
    téléchargement (`--download-voices`) récupère le `MODEL_CARD` de la voix
    dans le cache et refuse toute copie mentionnant lessac. Les modèles
    (~60 Mo/voix) vivent dans `cache/tts/voices/`, jamais dans le repo.
  - Nuance assumée : Piper ne concède aucun droit sur les modèles de voix et
    la question de savoir si un modèle entraîné est une œuvre dérivée de ses
    enregistrements n'est pas tranchée juridiquement ; la liste commerciale
    officielle garantit qu'aucun dataset restrictif n'est dans la chaîne,
    ce qui est le critère retenu ici. Ce n'est pas un avis juridique.
- **edge-tts** (écarté) : aucun document Microsoft n'autorise explicitement
  l'usage commercial de l'audio Edge Read Aloud dans des vidéos monétisées ;
  la licence du paquet ne couvre que son code, pas les voix Microsoft.
- **Kokoro-82M** (alternative crédible, non retenue pour l'instant) : poids
  Apache-2.0, voix anglaise de bonne qualité et une voix française
  `ff_siwis` (même corpus SIWIS CC BY 4.0, attribution requise). Plus lourd
  à installer/reproduire que Piper pour des voix off courtes ; à reconsidérer
  si la qualité Piper ne suffit pas.

## À venir (non implémenté)

1. **Musique libre de droits** : fond musical sous licence commerciale,
   mixage avec la voix, crédits dans la description.
2. **Visuels graphiques originaux (suite)** : zooms/annotations sur les
   indices des photos (flèches, cercles), vue 360° simulée par
   panoramique pour le format `which_country`, schéma de plaque kei en
   secours si la photo japonaise est trop basse résolution.
3. **Base de tips élargie** : passer de 4 exemples à un stock suffisant
   pour tenir le rythme quotidien (rotation des 4 formats), avec contrôle
   qualité des faits et des licences à chaque ajout. Voix des autres
   langues du format `regions` à choisir au cas par cas, sur le même
   critère de licence commerciale vérifiée.
4. **Planification quotidienne** : sélection automatique du tip du jour
   (rotation, pas de répétition), génération programmée (cron / GitHub
   Actions), file de validation humaine avant publication.
5. **Publication réseaux** : envoi vers TikTok (et déclinaisons Shorts /
   Reels), description et attributions générées, suivi des performances
   pour ajuster les formats.

## Choix techniques

- **Python + Pillow + ffmpeg** : simple, reproductible, pas de dépendance
  lourde. Les frames PNG intermédiaires permettent de contrôler visuellement
  chaque scène avant assemblage.
- **Données d'abord** : ajouter un tip = ajouter une entrée JSON validée,
  sans toucher au code. La validation protège les règles droits/langues.
- **Aucun téléchargement silencieux** : les images ne sont récupérées que
  via `--download-images`, les modèles de voix que via `--download-voices`,
  dans un cache local hors repo. Sans modèle en cache, le rendu voix échoue
  avec la marche à suivre plutôt que de retomber en silence.
