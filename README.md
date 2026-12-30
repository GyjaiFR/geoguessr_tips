# GeoGuessr Tips Daily

Daily video creation for GeoGuessr tips.

## Objectif

Une vidéo par jour, sur le thème des tips pour progresser à GeoGuessr.

Le but : apprendre les méta pratiques pour reconnaître un pays, ou différencier deux pays qui se ressemblent.

**Objectif de monétisation** : les vidéos ont vocation à être monétisées, donc le contenu doit être original et utilisable commercialement.

## Principe

Ce dépôt contient le code qui génère les vidéos — pas les vidéos elles-mêmes générées à la main. Le code servira ensuite à produire et publier la vidéo du jour sur les réseaux.

## Formats de vidéo

Trois thèmes en rotation (vertical 9:16, court) — stratégie affinée le
2026-12-30 : les anciens formats « éléments du jeu » et « régions » fusionnent,
car un élément de jeu finit toujours par désigner une région ou un pays précis.

1. **Quiz / trouve le pays** (`which_country`) — On montre un emplacement,
   avec si possible une vue 360°, puis on demande : quel est ce pays ? La
   réponse est ensuite expliquée avec les indices. Possibilité d'enchaîner
   3–4 devinettes rapides dans une vidéo.
2. **Différencier deux pays proches** (`two_countries_mixed`) — Ouverture
   **roulette drapeaux** : les drapeaux défilent très vite à gauche et à
   droite, s'arrêtent sur les deux pays avec un « VS » entre eux, puis
   indice 1, indice 2… pour les départager (ex. panneaux Espagne/Portugal).
   Pas de fausse devinette quand les candidats sont déjà annoncés.
3. **La méta / le tip** (`game_elements` + `regions`) — On part d'un indice
   parlant (bollards, lignes de route, sites/domaines, numéros, téléphone,
   maisons, tuiles…), on explique pourquoi il désigne ce pays ou cette
   région, une nouvelle image par nouvelle info, sur un fond visuel commun.
   Pour les régions, si possible **dans la langue du pays**, avec des
   **sous-titres traduits en anglais**.

Règles d'écriture des scripts : ne jamais énoncer l'évidence ni répéter en
redondance (dire qu'un mot est espagnol puis ajouter « Espagne » sonne
bébête) ; la voix apporte l'info nouvelle. Le CTA demande un commentaire
adapté au type de vidéo.

### Langues

- Thèmes 1 et 2, et tips pays du thème 3 : **en anglais**.
- Tips régions du thème 3 : dans la langue du pays si possible, sous-titres
  en anglais.

## Sources de recherche

Les tips s'appuieront notamment sur :

- [Plonk It — Guide to GeoGuessr](https://www.plonkit.net/guide) : guide par pays, structuré en identification du pays, indices régionaux, et indices très spécifiques.
- [GeoTips](https://geotips.net/) : tips et astuces par pays/région (caméra Street View, voiture Google, bollards, panneaux, plaques, langue, paysage…).

### Droits et attribution — important pour la monétisation

- Le guide Plonk It est sous licence **CC BY-NC-SA 4.0** : attribution, usage **non commercial uniquement**, partage dans les mêmes conditions. Mentionner Plonk It ne suffit donc pas pour un usage monétisé : copier, traduire ou adapter systématiquement leur guide dans des vidéos monétisées n'est pas couvert par cette licence.
- Pour GeoTips, aucune licence de réutilisation claire n'a été trouvée : par défaut, leurs textes et images sont protégés, et les mentionner ne donne pas de droit de réutilisation commerciale.
- **Approche retenue pour pouvoir monétiser** (confirmée le 2026-12-29) : utiliser ces sites comme sources de recherche pour apprendre et vérifier les faits (les faits eux-mêmes — ex. la couleur des bollards d'un pays — ne sont pas protégés), puis rédiger des tips originaux avec nos propres mots, notre propre sélection et nos propres visuels. Pour les images, on cherchera/sourcera nos propres images une fois l'info connue, en vérifiant leur licence commerciale, ou on créera nos visuels. Ne pas reprendre leurs textes, leurs images ni leurs captures Street View.
- Créditer les sources consultées en description reste une bonne pratique de transparence, mais ce n'est pas une licence.

## À définir

- [ ] Durée cible par format
- [ ] Structure d'un tip : titre, indice, explication, exemple / comparaison de deux pays
- [x] Base de tips : `data/` — un dossier par type de contenu (`which-country/`, `two-countries/`, `meta/`), un JSON par vidéo nommé par son sujet ; partagé GeoGuessr dans `data/common/` (catalogue, lexique de prononciation, pays, bibliothèque de visuels récurrents par catégorie : street-signs, bollards, flags, license-plates… avec licence/attribution/source et statut de vérification par visuel)
- [x] Visuels : illustrations originales (SALIDA/SAÍDA, enseigne fictive, carte France annotée, comparaison plaques) / images sous licence commerciale ; vues 360° à venir
- [x] Génération vidéo (rendu, voix TTS locale, sous-titres synchronisés ; musique de fond optionnelle `--music`)
- [ ] Publication sur les réseaux

## Statut

Concept, sources et formats définis le 2026-12-29 ; 4 exemples validés et images sourcées le 2026-12-30 ; squelette de code fonctionnel (voir section Code).

## Code

Squelette de génération vidéo en Python (Pillow pour les frames verticales
1080×1920, ffmpeg pour l'assemblage MP4). Détails et pipeline complet :
[docs/architecture.md](docs/architecture.md).

### Installation

Prérequis : Python ≥ 3.11, ffmpeg dans le PATH (pour la vidéo).

```bash
pip install -e '.[kokoro]'  # voix anglaise Kokoro af_heart (défaut EN) + Piper
pip install -e '.[tts]'   # Piper seul (défaut FR, option --engine piper)
pip install -e .          # sans voix : utiliser render --no-voice
# ou sans installation : PYTHONPATH=src python3 -m geoguessr_tips ...
```

### Commandes

```bash
geoguessr-tips list                 # lister les tips de data/
geoguessr-tips validate             # schéma, formats, langues, licences images
geoguessr-tips render <tip-id>      # frames + voix + sous-titres + MP4 dans output/<tip-id>/
geoguessr-tips render <tip-id> --download-voices   # télécharge le modèle de voix dans cache/ (explicite, 1re fois)
geoguessr-tips render <tip-id> --engine piper      # forcer Piper (défaut : Kokoro EN / Piper FR)
geoguessr-tips render <tip-id> --speed 0.90        # vitesse Kokoro (défaut : 0,90, af_heart verrouillée)
geoguessr-tips render <tip-id> --no-robot-check    # sans le score robot atelier-commun (optionnel)
geoguessr-tips render <tip-id> --no-voice          # sans voix : durées estimées, audio silencieux
geoguessr-tips render <tip-id> --frames-only
geoguessr-tips render <tip-id> --download-images   # télécharge les images sourcées dans cache/ (explicite)
geoguessr-tips render <tip-id> --download-flags    # télécharge les drapeaux officiels flag-icons MIT dans cache/flags/ (explicite)
geoguessr-tips attributions <tip-id>               # description avec crédits/licences (images + voix)
```

La voix est synthétisée en local (`src/geoguessr_tips/tts.py`), une scène
à la fois ; les durées des frames sont calées sur l'audio réel et les
sous-titres incrustés + fichiers `.srt` (et `.en.srt` pour le format
régions) sont synchronisés dessus. Depuis le casting du 2026-12-30, la
voix anglaise par défaut est **Kokoro-82M `af_heart` en version lente**
(`speed` 0,90, clauses découpées avec pauses variées dans les plages
  humaines — frontière de phrase 500–850 ms, interne 180–380 ms,
  débit par clause plafonné, mots es/pt prononcés dans leur langue,
  CV ≥ 0,30, graine stable par tip — crête −1 dB ;
poids Apache-2.0, modèle ONNX via sherpa-onnx + phonémisation espeak).
Aucune voix française n'ayant été retenue au casting, le français reste
pour l'instant sur Piper `fr_FR-siwis-medium` (SIWIS + Hi-Fi TTS,
CC BY 4.0), à recaster ; Piper reste aussi disponible en anglais via
`--engine piper` (voix `en_US-ljspeech-medium`, LJ Speech domaine
public). Licences et attributions (générées par `attributions`) :
détails dans [docs/architecture.md](docs/architecture.md). Les modèles
vivent dans `cache/` (Kokoro `cache/tts/kokoro/`, Piper
`cache/tts/voices/`, jamais commités) et ne sont téléchargés que via
`--download-voices`.

Après chaque rendu avec voix, si le vérificateur « robot » du projet
transverse **atelier-commun** est disponible (`ATELIER_COMMUN_CMD` /
`ATELIER_COMMUN_HOME`, `~/workspace/atelier-commun` ou PATH), la piste
voix est scorée, le score affiché et le JSON enregistré dans
`output/<tip-id>/voice.robot.json` ; s'il est absent, un message
l'indique et le rendu est inchangé (`--no-robot-check` pour sauter).

**Prononciation des mots étrangers** : règle transverse validée à
l'écoute le 2026-12-30 — un mot étranger est prononcé dans sa langue
(calle/salida en espagnol, rua/saída en portugais), pas à la manière
de la langue principale. Le mécanisme générique vit dans le projet
commun (`atelier_commun.prononciation`, importé quand atelier-commun
est découvrable, repli local synchronisé dans `tts.py` sinon pour
garder ce repo autonome) ; seul le lexique spécifique GeoGuessr
(`data/common/lexicon/pronunciation.json`, mot → voix espeak, à
étendre au fil des tips) vit ici.

Sans `--download-images`, le rendu utilise les images déjà présentes dans le
cache local (`cache/<tip-id>/`), les visuels graphiques générés
par le code (`src/geoguessr_tips/graphics.py` : roulette drapeaux animée du
format deux pays — drapeaux officiels flag-icons (MIT, SVG 4:3, même
collection pour tous les pays, `--download-flags` explicite vers
`cache/flags/`, motifs dessinés en repli), défilement
gauche/droite, arrêt sur les deux pays du tip avec « VS » — panneaux
SALIDA/SAÍDA, enseigne fictive « 04 00 00 00 00 », carte de France annotée
01–05, comparaison de plaques NL/UK) ou, à défaut, un placeholder indiquant
le visuel attendu. La carte utilise le fond domaine public sourcé s'il est
dans le cache (rasterisé par le code), sinon un contour schématique
original. Les images et vidéos générées ne sont jamais commitées
(`cache/` et `output/` sont gitignorés).

### Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

### État d'avancement

- ✅ Données : 4 exemples validés (un par format) dans `data/`
  (un dossier par type de contenu, un JSON par vidéo, ids stables ;
  partagé dans `data/common/` en sous-dossiers par nature),
  images sourcées Wikimedia Commons avec licences/attributions.
- ✅ Squelette : validation, rendu de frames, assemblage vidéo, attributions.
- ✅ Visuels graphiques originaux : SALIDA/SAÍDA, enseigne fictive, carte
  France annotée 01–05 (surlignage par scène), comparaison plaques NL/UK.
- ✅ Stratégie 3 thèmes + ouverture roulette drapeaux du format deux pays
  (animation générique selon les pays du tip, drapeaux officiels
  flag-icons MIT) ; mise en page deux colonnes avec stickers photo
  inclinés (pop à l'annonce) et tableau récapitulatif rempli ligne par
  ligne ; script du pilote Espagne/Portugal réécrit sans redondance,
  CTA commentaire.
- ✅ Voix TTS locale (Piper, licences commerciales vérifiées) + sous-titres
  synchronisés incrustés et exportés en `.srt` / `.en.srt`.
- ✅ Voix anglaise Kokoro `af_heart` lente par défaut (casting
  2026-12-30, Apache-2.0), Piper en option et défaut français (voix FR
  à recaster), validation robot atelier-commun optionnelle.
- ⏳ À venir : choix musique par format, planification quotidienne,
  publication réseaux.
