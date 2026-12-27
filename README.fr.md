# FarisMC

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | **Français** | [Español](README.es.md)

<img src="https://raw.githubusercontent.com/Kboushi/farismc/main/src/farismc/assets/icon.png" width="120" alt="FarisMC icon">

FarisMC est une application de bureau locale de création musicale pour macOS, développée avec Python, PySide6 et NumPy. Elle fonctionne nativement sur les Mac Apple Silicon et dispose d'une interface complète en six langues : 简体中文, English, العربية (de droite à gauche), Deutsch, Français et Español. Au premier lancement, vous choisissez la langue de l'interface (la langue de votre macOS est présélectionnée) ; vous pouvez en changer à tout moment dans **Présentation → Langue**, et l'application mémorise votre choix.

## Captures d'écran

![Fenêtre principale de FarisMC : pistes, piano roll, paroles, voie de vélocité et inspecteur d'instrument](docs/images/main-window.png)

![Vue Arrangement : clips, sections et marqueurs sur un morceau de 24 mesures](docs/images/arrangement-view.png)

![Mixeur : tranches de canal, bus, retours reverb et delay, limiteur maître et vumètres](docs/images/mixer-view.png)

## Documentation

- **Manuel en ligne** (anglais par défaut, changez de langue dans la barre supérieure) : <https://kboushi.github.io/farismc/>
  - [简体中文](https://kboushi.github.io/farismc/zh/) · [العربية](https://kboushi.github.io/farismc/ar/) · [Deutsch](https://kboushi.github.io/farismc/de/) · [Français](https://kboushi.github.io/farismc/fr/) · [Español](https://kboushi.github.io/farismc/es/)
- **Téléchargements :** <https://github.com/Kboushi/farismc/releases>

## Téléchargement et installation

Téléchargez la dernière version : [Versions de FarisMC](https://github.com/Kboushi/farismc/releases/latest).

1. Ouvrez `FarisMC-<version>-arm64.dmg`. La fenêtre d'installation est en anglais : faites glisser **FarisMC** sur le dossier **Applications**, puis éjectez l'image disque.
2. Lancez FarisMC depuis Launchpad ou Applications.
3. Au premier lancement, choisissez la langue de l'interface dans la liste (la langue de votre macOS est présélectionnée). Vous pourrez la changer plus tard dans **Présentation → Langue**.

Si macOS affiche un avertissement tel que **« Apple ne peut pas vérifier que “FarisMC” ne contient pas de logiciel malveillant… »**, cliquez sur **Terminé** (ne cliquez pas sur **Placer dans la corbeille**). Cela se produit parce que l'application est signée ad hoc et non notariée par Apple, et non parce qu'un logiciel malveillant a été détecté. FarisMC étant installé dans Applications, exécutez la commande suivante dans Terminal pour retirer l'attribut de quarantaine, puis rouvrez l'application :

```bash
xattr -dr com.apple.quarantine /Applications/FarisMC.app
```

Nécessite un Mac équipé d'Apple Silicon (M1/M2/M3/M4, arm64) et macOS 13 ou version ultérieure.

## Lancer depuis les sources

```bash
uv sync
uv run farismc                                # open an empty project
uv run farismc path/to/project.fmc            # open a project on startup
uv run farismc path/to/song.mid               # open a MIDI file (same as File → Import MIDI…)
FARISMC_LANGUAGE=de uv run farismc            # temporary UI language: zh / en / ar / de / fr / es
```

`uv` utilise automatiquement Python 3.15 comme indiqué dans `.python-version`.

## Créer le DMG

```bash
zsh packaging/build_dmg.sh
```

Le script utilise PyInstaller pour construire une application autonome `dist/FarisMC.app` (regroupant Python, PySide6, NumPy, PortAudio, les échantillons de chœur, pyworld, les trois extensions vocales et les projets d'exemple), puis `hdiutil` pour créer `dist/FarisMC-<version>-<arch>.dmg` avec une fenêtre d'installation par glisser-déposer vers Applications. Transmettez le DMG à d'autres personnes — un glisser vers Applications et c'est terminé : les voix système, les voix réelles et les exemples de **Fichier → Projets d'exemple** fonctionnent immédiatement.

## Fonctionnalités

- **Pistes mélodiques :** édition en piano roll avec 34 instruments (Piano électrique, Lead synthé, Basse, Nappe chaleureuse, Pluck, Cloche, Orgue, Lead distordu, Voix, Voix masculine, Violon, Violoncelle, Cordes, Harpe, Flûte, Clarinette, Saxophone, Trompette, Cor d'harmonie, Tuba, Piano acoustique, Clavecin, Marimba, Xylophone, Glockenspiel, Cloches tubulaires et plus encore).
- **Voix et paroles :** l'instrument Vocal chante des paroles en syllabes anglaises avec des échantillons de voyelles de chœur humain intégrés (ah/eh/ee/oh/oo) et un phrasé legato (fondus enchaînés de 35 ms entre les syllabes) ; l'instrument Voix masculine est une voix masculine synthétisée par formants, adaptée au rap. Les deux acceptent les syllabes anglaises et les kana japonais (un kana par note, par ex. き み を お も う) ; les paroles s'affichent sur les notes dans le piano roll.
- **Éditeur de paroles :** carte des paroles en dégradé sous l'éditeur affichant les lignes précédente / en cours / suivante pendant la lecture ; chœurs de fond entre parenthèses comme `(ooh)` ou `(ah)` ; voix composites lorsque plusieurs notes ou pistes chantent dans la même mesure ; traductions par mesure ; tableau des paroles par mesure avec nombre de syllabes, audition par mesure et import / export Enhanced LRC.
- **Paroles synchronisées (LRC) :** `src/farismc/lrc.py` génère du LRC standard / Enhanced LRC (horodatages de ligne, horodatages de mot, lignes de traduction bilingues, balises `[ti:] [ar:] [length:] [offset:]`) ; l'éditeur de paroles importe et exporte les fichiers `.lrc` (UTF-8 / GB18030).
- **Pistes batterie :** boîte à rythmes à séquenceur pas-à-pas avec clic droit « Copier la mesure N vers… ».
- **Effets par piste :** Aucun / Delay / Reverb, plus volume, panoramique, mute et solo.
- **Mixeur (v0.5) :** une bande de canal par piste (boutons EQ / COMP, M / S, panoramique, fader vertical avec affichage en dB, sélecteur d'effet) et une bande Master avec limiteur.
- **Égaliseur trois bandes :** low shelf (40–500 Hz), mid peak (200–8000 Hz, Q 0.3–4.0), high shelf (2–12 kHz), ±18 dB, activables indépendamment.
- **Compresseur :** seuil −48–0 dB, ratio 1–20:1, attaque 1–200 ms, relâchement 20–1000 ms, gain de compensation 0–24 dB, genou doux de 6 dB.
- **Limiteur Master :** activé par défaut ; limite en douceur les crêtes au-dessus de −1.9 dBFS pour que la sortie reste sous 0 dBFS.
- **Bus et retours (v0.6) :** jusqu'à 8 pistes bus avec leur propre volume, panoramique, EQ, compresseur et effet ; deux pistes de retour (Reverb / Delay) alimentées par les envois de chaque piste (Pré / Post, −∞–0 dB) ; mix d'effet par piste.
- **Compression sidechain (v0.6) :** choisissez une piste source sidechain et un filtre passe-haut de sidechain (désactivé ou 80–300 Hz) ; la source ne sert qu'à la détection et n'entre jamais dans la sortie.
- **Préréglages de mixage (v0.6) :** cinq préréglages d'égaliseur et cinq préréglages de compresseur (Flat / Vocal / Drums / Bass / Piano).
- **Courbes d'automatisation (v0.6) :** automatisez dans le temps le volume, la panoramique, les gains de l'EQ, le seuil du compresseur, le mix d'effet et le volume Master, avec interpolation linéaire ou de maintien et accrochage à la grille ; le WAV exporté suit l'automatisation.
- **Vue arrangement :** chronologie sur toute la chanson (pistes × mesures) pour les clips, marqueurs de section (couplet / refrain / pont / interlude / outro / personnalisé), carte de tempo multipoint (40–240 BPM, jusqu'à 8 nœuds) et carte de signature rythmique, opérations de structure (copier / coller / insérer / supprimer / déplacer des mesures, doubler / diviser par deux), et export MIDI avec marqueurs.
- **Vumètres de canal (v0.6) :** vumètres verticaux crête + RMS sur chaque bande de canal, de bus, de retour et Master, avec maintien d'écrêtage de 3 secondes et réinitialisation du mixage en un clic (↺).
- **Enregistrement (R) :** lit et enregistre les notes du clavier virtuel dans la piste mélodique en cours (crée une piste « Recording N » lorsqu'une piste batterie est sélectionnée), avec quantification 1/16 en option.
- **Sélection multiple et presse-papiers :** Shift+clic, lasso Shift+glisser, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, glisser et suppression par lot.
- **Édition de la vélocité :** bande de vélocité (afficher / masquer), vélocité numérique et préréglages courants.
- **Gestion des pistes :** ajouter, dupliquer, déplacer vers le haut / le bas, renommer, supprimer (jusqu'à 16 pistes).
- **MIDI :** export (SMF Type 1, un canal par piste, batterie sur le canal 10, 480 PPQ) et import (`.mid` sous forme de pistes, ou glisser un `.mid` sur l'icône de l'application) ; entrée de clavier MIDI externe via CoreMIDI avec actualisation à chaud.
- **Pistes audio et enregistrement (v0.8) :** créez une piste audio, choisissez le périphérique d'entrée, les canaux et la fréquence 44,1 / 48 kHz, enregistrez pendant la lecture avec écoute directe et vu-mètre, et obtenez un clip avec forme d'onde sur la timeline ; macOS demande l'autorisation du micro au premier usage avec une explication.
- **Import et édition audio (v0.8) :** importez WAV / AIFF (FLAC / MP3 avec soundfile optionnel) ; les clips à forme d'onde peuvent être déplacés, rognés des deux côtés, divisés, dupliqués, coupés, fondus, réglés en dB, zoomés et aimantés ; l'étirement temporel WSOLA (0,5×–2,0×) et la transposition (±12 demi-tons) par clip fonctionnent indépendamment ou suivent le BPM du projet.
- **Export, stems et mastering (v0.8) :** exportez en WAV 16 / 24 bits PCM ou 32 bits flottant à 44,1 / 48 / 96 kHz, morceau entier / boucle / sélection, avec analyse du crête, du true peak et du LUFS avant export ; l'export de stems écrit un WAV par piste plus le mix master dans un dossier au nom du projet ; l'export MP3 utilise un ffmpeg / lame installé ; la chaîne de mastering ajoute EQ master, compresseur de bus, limiteur brickwall (plafond −6 à −0,1 dBFS) et cibles de loudness (−14 / −16 / −23 LUFS), avec un true peak toujours ≤ 0 dBTP.
- **Fichiers de projet audio (v0.8) :** `.fmc` référence les fichiers audio externes par chemin relatif et propose de les relocaliser s'ils manquent à l'ouverture ; la sauvegarde automatique ne copie jamais l'audio ; **Fichier → Collecter les fichiers et enregistrer sous…** regroupe le projet et son audio dans un dossier.
- **Contrôleurs d'expression MIDI (v0.9) :** pitch bend au niveau de la note (±2 demi-tons, points de courbe modifiables), modulation (CC1), CC de canal et aftertouch ; le piano roll ajoute des pistes de contrôleur bend et modulation pour dessiner des courbes ; le pitch bend / la modulation d'un clavier MIDI externe sont enregistrés pendant la prise ; tous les contrôleurs s'appliquent à la lecture et à l'export.
- **Outils de rythme et de quantification (v0.9) :** Swing (50–75 % sur les croches ou doubles-croches), modèles de groove (extraits des notes ou intégrés), force de quantification 0–100 % et humanisation (décalages aléatoires de timing / vélocité / durée) ; s'appliquent aux mesures sélectionnées ou à toute la piste, toujours annulables.
- **Arpégiateur (v0.9) :** arpégiateur par piste (Up / Down / UpDown / Random / As Played) avec pas de 1/8 à 1/32, gate et plage d'octaves ; les accords tenus sont déployés automatiquement et prennent effet immédiatement à la lecture et à l'export.
- **Aides accords et gammes (v0.9) :** le verrouillage de gamme (majeur, mineur, pentatonique, mineur harmonique, dorien, mixolydien, blues) grise les touches hors gamme dans le piano roll ; l'éditeur d'accords conserve un marqueur d'accord par mesure, propose des préréglages courants et remplit un accord en un clic ; l'export MIDI / audio n'est jamais forcé de suivre la gamme.
- **Inspecteur d'instrument et sampler (v0.9) :** sélectionnez une piste mélodique pour régler ses macros de synthé (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Mix), qui s'appliquent au rendu et sont enregistrées avec le projet ; l'instrument « Sampler » charge des échantillons WAV / AIFF répartis sur une plage de hauteurs avec note de base, points de boucle et chemin relatif enregistré (un échantillon manquant ne rend muette que cette piste).
- **Projets :** ouvrir / enregistrer `.fmc`, importer un projet (fusionner les pistes), fichiers récents (8), sauvegarde automatique et récupération après plantage.
- **Apparence :** thème clair / sombre / suivre le système ; textes de l'interface, infobulles, boîtes de dialogue, menus et noms de batterie traduits en six langues (简体中文, English, العربية, Deutsch, Français, Español) ; l'arabe bascule en disposition de droite à gauche.
- **Icônes :** icônes linéaires Lucide (ISC) rendues à l'exécution pour correspondre à la couleur de premier plan du thème.
- **Projet d'exemple :** `examples/柠檬风味_原创钢琴曲.fmc` — un arrangement complet de 24 mesures avec un couplet en voix masculine anglaise, une section rap en japonais, des chœurs de fond, des traductions chinoises par mesure, un fichier `.lrc` bilingue et un document de paroles / traduction ; plusieurs variantes de voix l'accompagnent. Dans le DMG, ils sont intégrés à l'application — ouvrez-les via **Fichier → Projets d'exemple**.
- **Extensions :** les extensions de voix / d'instruments se trouvent dans `~/Library/Application Support/FarisMC/extensions/`, et le dossier intégré `assets/extensions/` de l'application est chargé automatiquement aussi (les copies utilisateur sont prioritaires). Le dossier `extensions/` du dépôt contient les trois extensions intégrées au DMG : `macos_voice.py` (macOS `say`), `sing_voice.py` (voix réelle + réglage de hauteur WORLD) et `neural_voice.py` (voix neuronale Kokoro-82M + WORLD). Voir [`extensions/README.md`](extensions/README.md).

## Raccourcis clavier

| Raccourci | Action |
| --- | --- |
| Space | Lecture / Pause |
| R | Démarrer / arrêter l'enregistrement |
| Return | Revenir au début |
| ⌘N / ⌘O / ⌘S / ⇧⌘S | Nouveau / Ouvrir / Enregistrer / Enregistrer sous |
| ⌘E | Exporter en WAV |
| ⇧⌘I | Importer un projet (fusionner les pistes) |
| ⌘Z / ⇧⌘Z | Annuler / Rétablir |
| Delete / Backspace | Supprimer les notes / frappes de batterie sélectionnées |
| ⌘A / ⌘C / ⌘V / ⌘X / ⌘D | Tout sélectionner / Copier / Coller / Couper / Dupliquer |
| L / M | Boucle / Métronome |
| ⌘= / ⌘− | Zoom avant / arrière sur la chronologie |
| A W S E D F T G Y H U J K | Piano virtuel (do à do aigu) |
| Z / X | Piano virtuel : octave inférieure / supérieure |
| Esc | Annuler le glisser / la sélection en cours |

## Projets, MIDI et extensions

- **Importer un projet :** Fichier → Importer un projet (fusionner les pistes)… (⇧⌘I) fusionne un autre projet `.fmc` dans le projet en cours ; si le projet en cours est vide, il l'adopte entièrement.
- **Export MIDI :** Fichier → Exporter MIDI… écrit un fichier SMF Type 1, 480 PPQ, avec tempo, signature rythmique, noms de pistes et programmes GM ; un canal par piste et batterie sur le canal GM 10.
- **Import MIDI :** Fichier → Importer MIDI… (ou choisissez un `.mid` dans la boîte de dialogue Ouvrir, ou passez un chemin `.mid` en ligne de commande). Les notes mélodiques sont associées aux instruments intégrés selon le programme GM, le canal de batterie correspond aux 24 pads de batterie, et les notes hors plage ou inconnues sont ignorées avec un décompte. Un projet vide adopte le fichier ; sinon, les pistes sont ajoutées (annulable).
- **Clavier MIDI externe :** macOS CoreMIDI, aucun pilote nécessaire. Activez-le dans **Entrée MIDI → Activer l'entrée MIDI externe** ; l'interrupteur est mémorisé.
- **Extensions :** le DMG inclut déjà `macos_voice.py` et `sing_voice.py`, donc les voix système et les voix réelles sont disponibles dès l'installation, sans aucune étape supplémentaire ; `neural_voice.py` est également inclus et fonctionne dès que le moteur léger est installé en un clic via **Fichier → Télécharger le moteur de voix neuronale…** (environ 121 Mo ; le même zip peut aussi être importé manuellement via Fichier → Importer un pack de voix…) ; dans un checkout des sources avec `kokoro` (PyTorch), le modèle en processus est utilisé à la place. Pour ajouter ou remplacer des extensions vous-même, exécutez `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"`, copiez-y des fichiers de `extensions/`, puis redémarrez FarisMC (les copies utilisateur priment sur les copies intégrées ; la variable `FARISMC_EXTENSIONS_DIR` limite l'analyse à ce seul dossier). Les instruments d'extension apparaissent à la fin des listes d'instruments. Une extension qui échoue est journalisée et ne fait jamais planter l'application ; les pistes utilisant un instrument d'extension reviennent à Electric Piano Vous pouvez aussi importer un pack de voix `.zip` directement via **Fichier → Importer un pack de voix…** (installé dans votre dossier d'extensions utilisateur et rechargé immédiatement, sans redémarrage ; une extension de même nom remplace la copie intégrée) ; `uv run python packaging/build_voice_pack.py` génère des packs partageables pour les trois extensions (`dist/FarisMC-voice-pack-neural-<version>.zip` et `dist/FarisMC-voice-pack-bundle-<version>.zip`), et `uv run python packaging/build_neural_runtime.py` construit `dist/FarisMC-voice-pack-neural-runtime.zip` — le pack autonome avec Python 3.12 relocalisable + modèle ONNX Kokoro (environ 121 Mo), installé dans `~/Library/Application Support/FarisMC/runtimes/neural/`. si l'extension est supprimée. Voir [`extensions/README.md`](extensions/README.md).

## Structure du projet

```text
src/farismc/__init__.py   Entry point (first-run language choice, startup)
src/farismc/i18n.py       UI translations for six languages
src/farismc/ui/           Main window, editors, mixer, arrangement, dialogs
src/farismc/assets/       Icons, choir samples and Lucide icon set
packaging/                DMG build scripts and installation notes
extensions/               Extensions vocales intégrées (incluses dans le DMG)
examples/                 Example project, lyrics and audio exports
docs/                     Online manual source (GitHub Pages)
```

## Licences

- **FarisMC** — Licence Apache 2.0.
- **Icônes Lucide** (v0.544.0, ISC) — fichiers SVG dans `src/farismc/assets/icons/`, voir [`src/farismc/assets/icons/LICENSE.txt`](src/farismc/assets/icons/LICENSE.txt).
- **Échantillons de chœur** (CC BY 4.0) — `src/farismc/assets/choir/` contient des échantillons de voyelles de chœur humain issus d'AgentSound **vocalset-choir**, dérivés du jeu de données VocalSet :

  > Choir samples derived from VocalSet (Wilkins, Seetharaman, Wahl, Pardo 2018), CC BY 4.0, https://doi.org/10.5281/zenodo.1442513

  CC BY 4.0 autorise l'utilisation commerciale, mais l'attribution ci-dessus doit être conservée dans les versions publiques (y compris la musique exportée avec ce logiciel). FarisMC a rogné, mixé en mono et aligné en sonie les échantillons ; voir [`src/farismc/assets/choir/ATTRIBUTION.txt`](src/farismc/assets/choir/ATTRIBUTION.txt).
- **Vocodeur WORLD** (via [pyworld](https://github.com/JeremyCCHsu/Python-Wrapper-for-World-Vocoder), MIT ; WORLD lui-même est sous licence BSD modifiée du HTS Working Group) — réglage de la hauteur pour les extensions de voix réelle et de voix neuronale.
- **Kokoro-82M** ([hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), Apache-2.0) — modèle de parole pour l'extension de voix neuronale ; les poids sont téléchargés lors de la première utilisation.
- **Voix `say` de macOS** — l'extension de voix réelle appelle le synthétiseur vocal du système (aucune donnée de voix n'est intégrée) ; l'audio exporté est soumis aux conditions de licence d'Apple pour les voix système.
