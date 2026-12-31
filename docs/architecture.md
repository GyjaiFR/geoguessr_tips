# Architecture — génération des vidéos GeoGuessr Tips

## Principe

Le code génère les vidéos, une par jour, à partir de données structurées.
Le contenu est 100 % original (voir la section droits du README) : les sites
de référence servent à apprendre et vérifier les faits, les images sont
sourcées avec une licence compatible avec la monétisation ou remplacées par
des visuels graphiques originaux.

## Pipeline

```
data/ (par format) ──► validation ──► voix off par scène (Kokoro EN / Piper FR, local)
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

- **Données** : `data/` — 4 exemples validés, un par format
  (`which_country`, `two_countries_mixed`, `game_elements`, `regions`),
  images sourcées Wikimedia Commons avec auteur/licence/attribution,
  alternatives graphiques notées quand aucune photo libre n'existe.
  **Règle de tri (2026-12-30, noms en anglais)** : par format dans
  `data/<format>/` — `which-country/`, `two-countries/`, `meta/`
  (thème 3 : `game_elements` + `regions`) — un fichier JSON par vidéo
  nommé par son sujet, id stable dans le fichier ; partagé entre
  formats mais propre à GeoGuessr dans `data/common/`, en
  sous-dossiers par nature (`catalog.json` : version/formats ;
  `lexicon/pronunciation.json` ; `flags/flags.json` : motifs de
  drapeaux + ordre de roulette ; `countries/countries.json` ;
  bibliothèque de visuels ci-dessous), chaque élément réutilisé
  depuis un seul endroit, rien en double partout ;
  code moteur commun dans `src/` ; transverse à tous les projets de
  contenu dans le projet commun atelier-commun (vérificateur robot,
  mécanisme de prononciation, profils de voix). Chargement :
  `load_tips("data")` ; l'ancien fichier unique `tips.json` reste
  accepté en rétrocompatibilité.
- **Bibliothèque de visuels récurrents** (`data/common/<catégorie>/`,
  idée Jean-Guy 2026-12-30) : les visuels GeoGuessr récurrents vivent
  en bibliothèque partagée par catégorie — `street-signs/` (panneaux
  de rue), `exit-signs/` (panneaux de sortie), `bollards/` (potelets),
  `flags/` (drapeaux officiels flag-icons), `license-plates/`,
  `street-scenes/`, `maps/` — mêmes
  catégories réutilisées avec des exemples différents selon les
  vidéos (une vidéo dédiée aux bollards, une autre comparant les
  bollards par pays, etc.). Chaque catégorie a un `index.json` ;
  chaque visuel y porte `id`, `kind` (`photo`/`graphic`), `countries`,
  et ses métadonnées **licence / attribution / source**
  (`author`, `licence`, `attribution`, `source_page`, `direct_url`)
  plus le **statut de vérification avant publication**
  (`verification_status` : `verified` / `to_verify` / `to_source`,
  détail dans `verify_before_publish`). Les tips référencent un
  visuel par `{"library_ref": "<catégorie>/<id>", "need": ...}` sans
  dupliquer les métadonnées ; le chargement résout les références,
  la validation contrôle bibliothèque et références (licences
  commerciales uniquement, avertissements sur les `to_verify`).
  Nouvelle catégorie = nouveau dossier sous `data/common/` avec son
  `index.json`, dès qu'un type de visuel devient récurrent.
  **Registre des sources** (`data/common/sources.json`, Jean-Guy
  2026-12-30) : sources validées par catégorie, à garder de côté quand
  une vidéo est validée et à réutiliser comme base pour les prochains
  pays. Privilégier les sous-catégories Wikimedia Commons par type de
  panneau et par pays (URLs vérifiées le 2026-12-30 : street signs,
  road signs, exit signs, bollards/traffic bollards, flags, license
  plates), puis Mapillary (CC BY-SA 4.0 par défaut, exceptions NC à
  écarter image par image). **Critère de recherche strict** : le nom ou
  la description source contient le mot-clé de la catégorie (ex.
  « flag », « street sign »), l'objet est certain (vraie plaque de rue,
  pas un panneau où le mot apparaît par hasard), vérification visuelle
  obligatoire avant intégration, rejet si ambigu, licence commerciale
  confirmée sur la page source. Plonk It (CC BY-NC-SA) et GeoTips :
  recherche/vérification des faits uniquement, jamais leurs
  images/textes pour du monétisé.
  Stratégie éditoriale (2026-12-30) : **3 thèmes** — quiz/trouve le pays,
  différencier deux pays proches, la méta/le tip (`game_elements` +
  `regions` fusionnés) ; les clés de format internes sont conservées.
  Écriture : jamais d'évidence énoncée ni de redondance, CTA demandant un
  commentaire adapté au type de vidéo. Pour le format deux pays, la
  question de fin demande une autre manière de différencier les deux pays
  (règle Jean-Guy du 2026-12-31) : « Know another way to tell X and Y
  apart? Tell me in the comments, and follow for a daily GeoGuessr
  tip. », avec les noms des deux pays de l'épisode. Hook d'ouverture
  standard du format « Tell Them Apart » (idée Jean-Guy du
  2026-12-31, formule du format prononcée par la voix dès
  l'ouverture, effet de marque) : « [Pays A], [Pays B]. Do you know
  how to tell them apart? Today, [one/two/three] clue(s) to help
  you find the geo meta. », nombre d'indices adapté à l'épisode
  (nombre de lignes `recap_table`), sans redondance avec la suite.
- **Chargement + validation** (`models.py`) : schéma, formats connus, règles
  de langue (formats 1–3 en anglais ; `regions` en langue locale avec
  sous-titres anglais), format deux pays = exactement 2 pays et ouverture
  roulette attendue, images sourcées avec licence commerciale ou
  alternative graphique présente, refus des licences NC/ND, avertissements
  pour les points à reconfirmer avant publication.
- **Rendu frames** (`render.py`) : frames verticales 1080×1920, fond
  coloré par format, titre, voix off en texte lisible, sous-titre anglais
  quand présent. Format deux pays (`recap_table`, 1 à 3 catégories) :
  fond propre au format (logo final The Geo Meta en filigrane
  centré dans la gouttière entre les deux colonnes, pins entiers et
  visibles, sur globe latitudes/longitudes discret, sans
  planisphère en points ; avatar source
  `data/common/branding/the-geo-meta-avatar.png`),
  deux pins corail/violet côte à côte en haut avec le petit titre
  du format « TELL THEM APART » (nom choisi par Jean-Guy le
  2026-12-31, pas « Spot the Difference » : la formule est déjà
  prononcée dans l'ouverture, bon pour l'effet de marque) et la date de l'épisode discrète à droite
  (champ `publish_date` ISO dans les données, affichée en anglais
  « Jan 5, 2027 » : chaque épisode est daté et unique), accent
  variable par continent (champ `continent` : halo + liseré sous
  le bandeau — Europe violet, Asie corail renforcé, Amériques
  turquoise discret, Afrique orange, Océanie bleu ; petit
  changement, effet de marque gardé), signature
  « THE GEO META » en bas, haut en
  « drapeau + nom VS nom + drapeau », progression des tips visible
  (« TIP n/N » + segments), mise en page deux colonnes tout le long
  occupant la hauteur utile (pays 1 à gauche, pays 2 à droite, en-tête
  de catégorie « TIP n · … » avec **étiquette couleur de difficulté**
  intégrée à droite du libellé quand le tip est donné (demande
  Jean-Guy 2026-12-31 ; champ `difficulty` obligatoire sur chaque
  ligne `recap_table`, validé : `beginner` bleu/très facile, `easy`
  vert/facile, `medium` orange/moyenne, `hard` rouge/difficile ;
  rappelée en pastille sous la catégorie dans le tableau récap ;
  pilote Espagne/Portugal : street signs et exit signs tous deux
  `easy` vert — recalibration Jean-Guy 2026-12-31 : salida/saída
  n'est pas difficile à retenir, l'orange était trop fort ; `easy`
  plutôt que `beginner` bleu car il faut tout de même repérer
  l'accent, le bleu restant pour les évidences type sens de
  conduite ou écriture. À l'inverse, les bollards sont
  typiquement `medium` orange, voire `hard` rouge : petits,
  variantes de formes/couleurs à mémoriser), drapeaux officiels en tête de colonne,
  photos agrandies contenues entières, jamais rognées), chaque indice
  en cliché/sticker incliné — vraie photo du
  cache si disponible, sinon carte graphique — avec mini-animation
  pop/flash à l'annonce, l'autre côté restant visible une fois révélé ;
  conclusion en tableau récapitulatif complet dès le départ (ligne par
  catégorie, colonne par pays avec drapeau en en-tête), ligne dont la
  voix parle surlignée en jaune, un segment parlé par catégorie
  (« Tip one, street signs: … ») ; pas de remplissage progressif.
  Chaque cellule réutilise en vignette (contain, jamais rognée) le
  visuel déjà montré pour le tip — vraie photo du cache ou carte
  graphique — avec le texte court en complément dessous, au lieu du
  texte seul (retour Jean-Guy 2026-12-31 : revoir les deux images
  du tip dans le tableau, ex. stops Thaïlande/Laos plutôt que
  « 3 characters » / « 2 characters » seuls) ; repli texte seul
  centré si aucun visuel n'est disponible. Vaut pour les trois
  variantes du tableau.
  Tout texte de cellule est wrappé et/ou réduit automatiquement
  (`_fit_cell_text`, une ligne lisible préférée à deux lignes avec
  orpheline) pour rester dans sa cellule — retour Jean-Guy
  2026-12-31, « ulica · ł ę » collait « ulice · ř ů ». Même
  contrôle pour la bulle-étiquette sous l'image de chaque colonne
  (`_column_chip_geometry`) : texte mesuré, police réduite ou
  retour à la ligne, bulle toujours contenue dans la colonne avec
  marges — retour Jean-Guy 2026-12-31, « short yellow » (Laos)
  sortait des bordures de sa colonne. Scène de fin (CTA) : carte
  occupant la hauteur utile jusqu'en bas, **deux paragraphes**
  centrés et aérés (question en grand, puis appel aux
  commentaires/abonnement, pins corail/violet en séparateur),
  polices réduites ensemble si noms de pays longs ; **espace avant
  le « ? »** à l'affichage (typographie française, même en
  anglais : carte de fin, bandeau sous-titre, SRT en espace
  insécable), texte parlé inchangé — retours Jean-Guy 2026-12-31,
  bloc de fin trop compact et « ? » collé à la question. Trois
  variantes comparables (`recap_variant`) : `multiline` (défaut),
  `large` (tableau agrandi), `inverted` (pays sur le côté en
  lignes, indices en colonnes, colonne parlée surlignée) ; planche
  comparative produite pour Jean-Guy, choix en attente. La scène `flag_roulette` est
  animée : sous-frames à 30 fps sur toute sa durée (une par image
  encodée, aucune duplication), roulette calée en 1,6 s pendant que
  la voix dit les deux pays, puis, pendant le reste du hook parlé,
  animation d'ouverture pour ne pas laisser l'écran figé entre
  l'arrêt des drapeaux et le premier tip : drapeaux choisis qui
  pulsent (anneau jaune), « VS » qui respire, pins corail/violet en
  chute rebondissante, titre « TELL THEM APART » révélé mot à mot en
  pop sur « Do you know how to tell them apart? », puis bandeau
  « TODAY · N CLUES » sur « Today, two clues… » avec segments des
  tips se remplissant jusqu'au tip 1. Phases calées en fraction de
  la durée du segment, donc synchronisées en proportion sur les
  phrases quelle que soit la paire. Ouverture nerveuse (retour
  Jean-Guy 2026-12-31 : impression de début ralenti exprès, latence
  visible, « Poland » dit assez lentement) : diagnostic mesuré —
  15 fps doublés à l'encodage, queue d'ease-out de la roulette
  2,6 s, et surtout les noms de pays synthétisés en clauses isolées
  d'un mot (allongement final + pauses, ~2,7 s avant la question,
  débit net de la voix pourtant cohérent avec le corps à af_heart
  0,90). Correction : 30 fps, roulette 1,6 s, « Poland, Czechia. »
  et « Today, … » synthétisés d'un bloc (`tts.split_clauses`),
  pauses phrase/question/scène validées inchangées, formule et
  effet de marque gardés.
  Zone image, par priorité : visuel graphique original forcé,
  photo du cache local, visuel graphique de secours, placeholder indiquant
  le visuel attendu. Durées réparties au prorata des mots de la voix off.
- **Visuels graphiques** (`graphics.py`) : générés en Pillow
  (sur-échantillonnage ×2) ; assets tiers sourcés dans `data/common/`
  avec licence commerciale : fond de carte France domaine public et
  drapeaux officiels flag-icons.
  - **Drapeaux officiels** : collection unique flag-icons 7.10.0
    (lipis, MIT, Copyright (c) 2013 Panayiotis Lipiridis, licence lue
    sur le repo officiel le 2026-12-30), SVG 4:3 par code ISO téléchargés
    explicitement (`--download-flags`) dans `cache/flags/` (jamais
    commités, LICENSE incluse), rasterisés via ffmpeg/librsvg, utilisés
    par la roulette, les en-têtes de colonnes et le tableau récap ;
    crédit MIT en description (`attributions`). Motifs simplifiés
    dessinés en code en repli si le cache est absent.
  - **Roulette drapeaux** (`flag_roulette`) : ouverture du format deux
    pays. Deux colonnes de drapeaux officiels 4:3 (jamais déformés)
    défilent vite avec traînée de vitesse, sans cage ni bordure autour,
    décélèrent (ease-out cubique sur ~80 % de la scène) et s'arrêtent sur
    les deux pays du tip, trois drapeaux visibles à l'arrêt de chaque
    côté (précédent / choisi au centre / suivant) ; le drapeau choisi
    est agrandi avec une bordure jaune de surbrillance, les voisins en
    retrait (plus petits, estompés), nom du pays en pastille collée au
    bas du drapeau central, « VS » central en pop. Générique : pilotée par `countries` du tip, réutilisable pour
    les futures paires (France/Belgique, Pays-Bas/Belgique, baltes…).
  - Panneaux d'autoroute **SALIDA** (Espagne) / **SAÍDA** (Portugal),
    Í en jaune, sans cercle, trait ni pastille zoom (le jaune suffit,
    Jean-Guy 2026-12-31) ; aucun petit texte
    pays/légende sur la carte (en-tête et colonnes le disent déjà).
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
- **Voix TTS** (`tts.py`) : synthèse locale, un segment parlé par scène +
  récap + CTA, cache audio par hash moteur+texte+voix+vitesse dans
  `cache/tts/audio/`, durées de frames calées sur l'audio réel + pause de
  respiration (pause de scène variée 350–850 ms par défaut), piste voix
  complète assemblée en WAV 44,1 kHz (`voice.wav`). Moteur par défaut
  depuis le casting du 2026-12-30 : **Kokoro-82M `af_heart` lente**
  (`speed` 0,90, verrouillée après casting en trois tours) en anglais — modèle ONNX `kokoro-multi-lang-v1_0` via
  sherpa-onnx, phonémisation espeak via `piper_phonemize` (repli :
  phonémiseur espeak-ng de piper-tts, `piper_phonemize` n'étant pas sur
  PyPI), clauses synthétisées séparément avec pauses explicites
  variées aux ponctuations (PausePolicy : durées déterministes par
  graine de tip, log-normale stratifiée dans les plages humaines —
  frontière de phrase 500–850 ms (plancher relevé après écoute
  du pilote le 2026-12-30), interne 180–380 ms, avant indice
  260–550 ms, scène 500–900 ms, débit par clause plafonné à
  205 mots/min par régénération ralentie bornée,
  CV cible ≥ 0,30 ; médianes basses pour maîtriser le silence total ;
  --no-pause-variation / --pause-seed / --pause pour forcer),
  normalisation crête −1 dB, mots étrangers connus
  (calle/salida en es, rua/saída en pt) phonémisés dans leur
  langue via bascule espeak, phonèmes injectés dans la clause —
  mécanisme générique transverse du projet commun
  (`atelier_commun.prononciation`, règle validée à l'écoute le
  2026-12-30 pour tous les projets ; importé quand atelier-commun
  est découvrable, repli local synchronisé dans `tts.py` sinon),
  lexique spécifique côté projet dans
  `data/common/lexicon/pronunciation.json`. **Piper** reste l'option `--engine piper` et le
  défaut français (aucune voix FR retenue au casting, à recaster) ; son
  texte parlé garde les réécritures de prononciation (calle → « cah-yeh »,
  indicatifs français épelés « zéro quatre », GeoGuessr → « Geo
  Guesser ») sans modifier les sous-titres. Modèles en cache non commité
  (`cache/tts/kokoro/` ~350 Mo, `cache/tts/voices/` ; l'ancien cache
  `cache/casting/kokoro-multi-lang-v1_0/` est reconnu), téléchargement
  explicite via `--download-voices`, erreur explicite si absent. Voir
  « Choix du moteur TTS » ci-dessous pour les licences.
- **Validation robot optionnelle** (`robot.py`) : après génération de la
  piste voix, si le vérificateur du projet transverse atelier-commun est
  disponible (découverte : `ATELIER_COMMUN_CMD`, `ATELIER_COMMUN_HOME`,
  `~/workspace/atelier-commun`, PATH ; import Python
  `atelier_commun.robot_check.scorer(audio, texte, langue)` ou CLI
  `atelier-commun robot-check --audio … --text … --language …` imprimant
  un JSON), la piste est scorée, le score affiché et le JSON enregistré
  dans `output/<tip-id>/voice.robot.json`. Absent ou en erreur : message
  clair, rendu inchangé. `--no-robot-check` pour sauter.
- **Sous-titres synchronisés** (`subtitles.py` + `render.py`) : en mode
  voix, le gros texte de voix off est remplacé par un bandeau sous-titre
  sous la zone image, synchronisé scène par scène (anglais pour le format
  `regions`) ; le récap et le CTA deviennent deux frames distinctes, chacune
  sur son segment. Export `.srt` dans la langue du tip et `.en.srt` quand
  la traduction anglaise est requise, calés sur l'audio réel (ou sur les
  durées estimées en `--no-voice`).
- **Vidéo** (`video.py`) : assemblage ffmpeg (H.264, yuv420p, 30 fps,
  piste voix, ou piste silencieuse en `--no-voice`, faststart).
- **Musique de fond par défaut** (`video.py`, `cli.py`) : appliquée
  automatiquement à **tous les rendus, sans option manuelle** —
  « Wallpaper » Kevin MacLeod (CC BY 4.0) depuis
  `cache/music/wallpaper.mp3`, fond très léger sous la voix, niveau
  mesuré (volumedetect) à 23 dB sous le niveau moyen de la voix
  (niveau validé à l’écoute par Jean-Guy le 2026-12-30 après un
  test à 20 dB), départ 5 s, fondu entrée 1 s / sortie 2 s, boucle
  si la piste est plus courte que la vidéo, voix et timings
  inchangés (`amix normalize=0`). `--no-music` pour s'en passer,
  `--music <fichier>` pour une autre piste (licence commerciale
  vérifiée, jamais commitée), `--music-under-voice-db` pour un
  autre écart **positif** : passer 23 pour « -23 dB sous la voix »,
  jamais -23 (incident du 2026-12-31 : deux pilotes rendus avec
  -23, musique 23 dB au-dessus de la voix, gain +16 dB au lieu de
  -30 dB ; les valeurs ≤ 0 sont désormais refusées par la CLI et
  par `MusicMix`). Si la piste par défaut est absente du cache,
  avertissement clair et rendu sans musique. Le crédit Wallpaper
  est inclus par défaut dans `attributions` (`--no-music` l'ôte).
- **CLI** (`cli.py`) : `list`, `validate`, `render <tip-id>`
  (`--frames-only`, `--download-images` et `--download-voices` explicites,
  `--no-voice`, `--engine kokoro|piper`, `--voice`, `--speed` Kokoro,
  `--length-scale` Piper, `--pause`, `--no-robot-check`, `--download-flags`,
  `--music`, `--no-music`,
  `--music-under-voice-db`, `--music-start`, `--music-credit`,
  `--video-name`, `--out`, `--cache`), `attributions <tip-id>`
  (`--engine`/`--voice`/`--music-credit`/`--no-music`, description prête à publier
  avec crédits images, voix et musique).
- **Tests** (`tests/`) : validation des 4 exemples réels, règles de langue
  et de licence, durées, attributions, génération et dimensions de chaque
  graphique, roulette drapeaux (animation, arrêt sur la paire, générique,
  durée préservée) et script Espagne/Portugal réécrit (pas de fausse
  devinette, pas de redondance, CTA commentaire), surlignage progressif de
  la carte, repli schématique sans SVG, dispatch par identifiant de visuel,
  rendu de frames en dossier temporaire, plan de narration et sous-titres
  avec moteur TTS simulé (aucun réseau ni modèle dans les tests), mode
  `--no-voice` inchangé.

Les images et modèles de voix téléchargés restent dans `cache/` (gitignoré)
et les sorties dans `output/` (gitignoré) : le repo ne contient ni images,
ni vidéos, ni modèles.

## Choix du moteur TTS (licences vérifiées le 2026-12-30)

Critère n°1 : licence claire pour des vidéos monétisées, voix anglaise et
française, reproductible en local.

- **Piper** (retenu en français et en option anglaise) : moteur local OHF-Voice/piper1-gpl, **GPL-3.0-or-later**
  (le code du moteur ; nos vidéos ne redistribuent pas le moteur). Les voix
  ont leurs propres conditions, héritées de leurs données d'entraînement
  **et** de la voix de base dont elles sont dérivées. Le projet publie une
  liste officielle des voix dont toute la chaîne permet l'usage commercial
  (`docs/COMMERCIAL_USE.md` du repo Piper) ; nos voix par défaut en viennent :
  - anglais (option `--engine piper`) : `en_US-ljspeech-medium`, dataset
    **LJ Speech, domaine public**, entraîné de zéro — aucune attribution
    requise (crédit donné par transparence dans la description) ;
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
- **Kokoro-82M** (retenu en anglais après casting à l'écoute le
  2026-12-30, voix `af_heart` `speed` 0,90 verrouillée) : poids et voix
  **Apache-2.0** (hexgrad), attribution donnée par transparence dans la
  description via `attributions`. Une part de l'entraînement est de
  l'audio synthétique de fournisseurs commerciaux ; leurs conditions
  lient l'auteur du modèle, pas les utilisateurs des poids Apache-2.0.
  La voix française `ff_siwis` (corpus SIWIS CC BY 4.0, attribution
  requise si utilisée) n'a pas été retenue au casting — pas plus que les
  autres voix françaises testées : le français reste sur Piper
  `fr_FR-siwis-medium` pour l'instant, **à recaster**. Mise en œuvre :
  export ONNX sherpa-onnx du modèle multi-langue (CPU, sans torch),
  téléchargé explicitement depuis les releases sherpa-onnx.

## À venir (non implémenté)

1. **Choix musique par format** : mixage implémenté (voir ci-dessus) ;
   reste à décider à l'écoute quels formats portent un fond musical
   (formats sans voix type cartes de France pressentis) et quelle
   piste/licence par projet.
2. **Visuels graphiques originaux (suite)** : zooms/annotations sur les
   indices des photos (flèches, cercles), vue 360° simulée par
   panoramique pour le format `which_country`, schéma de plaque kei en
   secours si la photo japonaise est trop basse résolution.
3. **Base de tips élargie** : passer de 4 exemples à un stock suffisant
   pour tenir le rythme quotidien (rotation des 3 thèmes), avec contrôle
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
