# Architecture — génération des vidéos GeoGuessr Tips

## Principe

Le code génère les vidéos, une par jour, à partir de données structurées.
Le contenu est 100 % original (voir la section droits du README) : les sites
de référence servent à apprendre et vérifier les faits, les images sont
sourcées avec une licence compatible avec la monétisation ou remplacées par
des visuels graphiques originaux.

## Pipeline

```
data/tips.json ──► validation ──► frames PNG 1080x1920 (Pillow)
                                        │
                    images sourcées ────┤ (cache local, téléchargement explicite)
                    visuels originaux ──┘
                                        ▼
                              assemblage MP4 (ffmpeg)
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
- **Vidéo** (`video.py`) : assemblage ffmpeg (H.264, yuv420p, 30 fps,
  piste audio silencieuse pour compatibilité réseaux, faststart).
- **CLI** (`cli.py`) : `list`, `validate`, `render <tip-id>`
  (`--frames-only`, `--download-images` explicite, `--out`, `--cache`),
  `attributions <tip-id>` (description prête à publier avec crédits).
- **Tests** (`tests/`) : validation des 4 exemples réels, règles de langue
  et de licence, durées, attributions, génération et dimensions de chaque
  graphique, surlignage progressif de la carte, repli schématique sans SVG,
  dispatch par identifiant de visuel, rendu de frames en dossier temporaire.

Les images téléchargées restent dans `cache/` (gitignoré) et les sorties
dans `output/` (gitignoré) : le repo ne contient ni images ni vidéos.

## À venir (non implémenté)

1. **Voix TTS** : synthèse vocale de la voix off (anglais pour les formats
   1–3, langue du pays pour `regions`), calage des durées de scènes sur
   l'audio réel plutôt que sur le nombre de mots.
2. **Sous-titres synchronisés** : sous-titres mot à mot ou par phrase,
   incrustés dans les frames ou en piste séparée.
3. **Musique libre de droits** : fond musical sous licence commerciale,
   mixage avec la voix, crédits dans la description.
4. **Visuels graphiques originaux (suite)** : zooms/annotations sur les
   indices des photos (flèches, cercles), vue 360° simulée par
   panoramique pour le format `which_country`, schéma de plaque kei en
   secours si la photo japonaise est trop basse résolution.
5. **Base de tips élargie** : passer de 4 exemples à un stock suffisant
   pour tenir le rythme quotidien (rotation des 4 formats), avec contrôle
   qualité des faits et des licences à chaque ajout.
6. **Planification quotidienne** : sélection automatique du tip du jour
   (rotation, pas de répétition), génération programmée (cron / GitHub
   Actions), file de validation humaine avant publication.
7. **Publication réseaux** : envoi vers TikTok (et déclinaisons Shorts /
   Reels), description et attributions générées, suivi des performances
   pour ajuster les formats.

## Choix techniques

- **Python + Pillow + ffmpeg** : simple, reproductible, pas de dépendance
  lourde. Les frames PNG intermédiaires permettent de contrôler visuellement
  chaque scène avant assemblage.
- **Données d'abord** : ajouter un tip = ajouter une entrée JSON validée,
  sans toucher au code. La validation protège les règles droits/langues.
- **Aucun téléchargement silencieux** : les images ne sont récupérées que
  via `--download-images`, dans un cache local hors repo.
