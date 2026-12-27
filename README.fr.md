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

Le script utilise PyInstaller pour construire une application autonome `dist/FarisMC.app` (regroupant Python, PySide6, NumPy, PortAudio, les échantillons de chœur, pyworld, les trois extensions vocales, la liaison Ableton Link (`aalink`), la liaison d'hôte VST3 (`pedalboard`), le worker de plugins et les projets d'exemple), puis `hdiutil` pour créer `dist/FarisMC-<version>-<arch>.dmg` avec une fenêtre d'installation par glisser-déposer vers Applications. Transmettez le DMG à d'autres personnes — un glisser vers Applications et c'est terminé : les voix système, les voix réelles et les exemples de **Fichier → Projets d'exemple** fonctionnent immédiatement.

## Fonctionnalités

- **Pistes mélodiques :** édition en piano roll avec 62 instruments regroupés en catégories repliables (Claviers, Synthés, Cordes, Bois, Cuivres, Percussions, Instruments du monde et Voix — du piano électrique et de l'orgue d'église à la guitare acoustique, au guzheng, à l'erhu, au sitar et au duduk).
- **Voix et paroles :** l'instrument Vocal chante des paroles en syllabes anglaises avec des échantillons de voyelles de chœur humain intégrés (ah/eh/ee/oh/oo) et un phrasé legato (fondus enchaînés de 35 ms entre les syllabes) ; l'instrument Voix masculine est une voix masculine synthétisée par formants, adaptée au rap. Les deux acceptent les syllabes anglaises et les kana japonais (un kana par note, par ex. き み を お も う) ; les paroles s'affichent sur les notes dans le piano roll.
- **Éditeur de paroles :** carte des paroles en dégradé sous l'éditeur affichant les lignes précédente / en cours / suivante pendant la lecture ; chœurs de fond entre parenthèses comme `(ooh)` ou `(ah)` ; voix composites lorsque plusieurs notes ou pistes chantent dans la même mesure ; traductions par mesure ; tableau des paroles par mesure avec nombre de syllabes, audition par mesure et import / export Enhanced LRC.
- **Paroles synchronisées (LRC) :** `src/farismc/lrc.py` génère du LRC standard / Enhanced LRC (horodatages de ligne, horodatages de mot, lignes de traduction bilingues, balises `[ti:] [ar:] [length:] [offset:]`) ; l'éditeur de paroles importe et exporte les fichiers `.lrc` (UTF-8 / GB18030).
- **Pistes batterie :** boîte à rythmes à séquenceur pas-à-pas avec clic droit « Copier la mesure N vers… » ; Shift+glisser ou Shift+clic sélectionne les frappes, Delete / Backspace supprime la sélection et Échap l'efface.
- **Effets par piste :** Aucun / Delay / Reverb, plus volume, panoramique, mute et solo.
- **Mixeur (v0.5) :** une bande de canal par piste (boutons EQ / COMP, M / S, panoramique, fader vertical avec affichage en dB, sélecteur d'effet) et une bande Master avec limiteur.
- **Égaliseur trois bandes :** low shelf (40–500 Hz), mid peak (200–8000 Hz, Q 0.3–4.0), high shelf (2–12 kHz), ±18 dB, activables indépendamment.
- **Compresseur :** seuil −48–0 dB, ratio 1–20:1, attaque 1–200 ms, relâchement 20–1000 ms, gain de compensation 0–24 dB, genou doux de 6 dB.
- **Limiteur Master :** activé par défaut ; limite en douceur les crêtes au-dessus de −1.9 dBFS pour que la sortie reste sous 0 dBFS.
- **Bus et retours (v0.6) :** jusqu'à 8 pistes bus avec leur propre volume, panoramique, EQ, compresseur et effet ; deux pistes de retour (Reverb / Delay) alimentées par les envois de chaque piste (Pré / Post, −∞–0 dB) ; mix d'effet par piste.
- **Compression sidechain (v0.6) :** choisissez une piste source sidechain et un filtre passe-haut de sidechain (désactivé ou 80–300 Hz) ; la source ne sert qu'à la détection et n'entre jamais dans la sortie.
- **Préréglages de mixage (v0.6) :** cinq préréglages d'égaliseur et cinq préréglages de compresseur (Flat / Vocal / Drums / Bass / Piano).
- **Courbes d'automatisation (v0.6) :** automatisez dans le temps le volume, la panoramique, les gains de l'EQ, le seuil du compresseur, le mix d'effet et le volume Master, avec interpolation linéaire ou de maintien et accrochage à la grille ; le WAV exporté suit l'automatisation.
- **Vue arrangement :** chronologie sur toute la chanson (pistes × mesures) pour les clips, marqueurs de section (couplet / refrain / pont / interlude / outro / personnalisé), carte de tempo multipoint (40–240 BPM, jusqu'à 8 nœuds, plaçables sur n'importe quel temps d'une mesure) et carte de signature rythmique, opérations de structure (copier / coller / insérer / supprimer / déplacer des mesures, doubler / diviser par deux), et export MIDI avec marqueurs.
- **Vumètres de canal (v0.6) :** vumètres verticaux crête + RMS sur chaque bande de canal, de bus, de retour et Master, avec maintien d'écrêtage de 3 secondes et réinitialisation du mixage en un clic (↺).
- **Enregistrement (R) :** lit et enregistre les notes du clavier virtuel dans la piste mélodique en cours (crée une piste « Recording N » lorsqu'une piste batterie est sélectionnée), avec quantification 1/16 en option.
- **Sélection multiple et presse-papiers :** Shift+clic, lasso Shift+glisser, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, glisser et suppression par lot.
- **Édition de la vélocité :** bande de vélocité (afficher / masquer), vélocité numérique et préréglages courants.
- **Gestion des pistes :** ajouter, dupliquer, déplacer vers le haut / le bas, renommer, supprimer (jusqu'à 16 pistes).
- **MIDI :** export (SMF Type 1, un canal par piste, batterie sur le canal 10, 480 PPQ) et import (`.mid` sous forme de pistes, ou glisser un `.mid` sur l'icône de l'application) ; entrée de clavier MIDI externe via CoreMIDI avec actualisation à chaud.
- **Pistes audio et enregistrement (v0.8) :** créez une piste audio, choisissez le périphérique d'entrée, les canaux et la fréquence 44,1 / 48 kHz, enregistrez pendant la lecture avec écoute directe et vu-mètre, et obtenez un clip avec forme d'onde sur la timeline ; macOS demande l'autorisation du micro au premier usage avec une explication.
- **Import et édition audio (v0.8) :** importez WAV / AIFF / FLAC / MP3 (les formats compressés sont décodés par pedalboard intégré) ; les clips à forme d'onde peuvent être déplacés, rognés des deux côtés, divisés, dupliqués, coupés, fondus, réglés en dB, zoomés et aimantés ; l'étirement temporel WSOLA (0,5×–2,0×) et la transposition (±12 demi-tons) par clip fonctionnent indépendamment ou suivent le BPM du projet.
- **Montage de la forme d'onde audio (v1.2.4) :** les clips audio peuvent être lus à l'envers, inversés en phase (deux bascules annulables) et normalisés à un pic de −1 dB depuis le menu contextuel du clip ou **Traitement du clip** dans sa fenêtre ; faites glisser les poignées blanches de fondu sur le bord supérieur d'un clip pour régler le fondu d'entrée / de sortie (aimanté au 1/4 de temps), l'enveloppe gain / fondu s'affichant en surimpression lorsqu'elle est active.
- **Panneau d'enregistrement minimaliste (v1.2.4) :** le bouton **Enregistrer de l'audio…** de la barre d'outils ouvre un panneau compact : piste et plage cibles, Démarrer / Arrêter, forme d'onde en direct sur 12 secondes, vumètre d'entrée et chrono ; sous « Plus d'options » : décompte (désactivé / 1 mesure / 2 mesures, 1 mesure par défaut), arrêt automatique en fin de projet, périphérique / canal / fréquence d'échantillonnage, écoute, lecture de référence et **Nettoyer le bruit après l'enregistrement** en option (préréglage Voix par défaut). En cas de saturation, il avertit et limite doucement ; lecture, référence et décompte se terminent avant l'enregistrement.
- **Export, stems et mastering (v0.8) :** exportez en WAV 16 / 24 bits PCM ou 32 bits flottant à 44,1 / 48 / 96 kHz, morceau entier / boucle / sélection, avec analyse du crête, du true peak et du LUFS avant export ; l'export de stems écrit un WAV par piste plus le mix master dans un dossier au nom du projet ; l'export MP3 utilise un ffmpeg / lame installé ; la chaîne de mastering ajoute EQ master, compresseur de bus, limiteur brickwall (plafond −6 à −0,1 dBFS) et cibles de loudness (−14 / −16 / −23 LUFS), avec un true peak toujours ≤ 0 dBTP.
- **Fichiers de projet audio (v0.8) :** `.fmc` référence les fichiers audio externes par chemin relatif et propose de les relocaliser s'ils manquent à l'ouverture ; la sauvegarde automatique ne copie jamais l'audio ; **Fichier → Collecter les fichiers et enregistrer sous…** regroupe le projet et son audio dans un dossier.
- **Contrôleurs d'expression MIDI (v0.9) :** pitch bend au niveau de la note (±2 demi-tons, points de courbe modifiables), modulation (CC1), CC de canal et aftertouch ; le piano roll ajoute des pistes de contrôleur bend et modulation pour dessiner des courbes ; le pitch bend / la modulation d'un clavier MIDI externe sont enregistrés pendant la prise ; tous les contrôleurs s'appliquent à la lecture et à l'export.
- **Outils de rythme et de quantification (v0.9) :** Swing (50–75 % sur les croches ou doubles-croches), modèles de groove (extraits des notes ou intégrés), force de quantification 0–100 % et humanisation (décalages aléatoires de timing / vélocité / durée) ; s'appliquent aux mesures sélectionnées ou à toute la piste, toujours annulables.
- **Arpégiateur (v0.9) :** arpégiateur par piste (Up / Down / UpDown / Random / As Played) avec pas de 1/8 à 1/32, gate et plage d'octaves ; les accords tenus sont déployés automatiquement et prennent effet immédiatement à la lecture et à l'export.
- **Aides accords et gammes (v0.9) :** le verrouillage de gamme (majeur, mineur, pentatonique, mineur harmonique, dorien, mixolydien, blues) grise les touches hors gamme dans le piano roll ; l'éditeur d'accords conserve un marqueur d'accord par mesure, propose des préréglages courants et remplit un accord en un clic ; l'export MIDI / audio n'est jamais forcé de suivre la gamme.
- **Inspecteur d'instrument et sampler (v0.9) :** sélectionnez une piste mélodique pour régler ses macros de synthé (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Tone, Vibrato, Vibrato Rate, Mix — Tone, Vibrato et Vibrato Rate ajoutés en v1.2.4), qui s'appliquent au rendu et sont enregistrées avec le projet ; l'instrument « Sampler » charge des échantillons WAV / AIFF répartis sur une plage de hauteurs avec note de base, points de boucle et chemin relatif enregistré (un échantillon manquant ne rend muette que cette piste).
- **Hôte de plugins (v1.0) :** les Audio Units de macOS (instruments et effets natifs du système) sont analysés, chargés et modifiés dans **Plugins → Gestionnaire de plugins…** (activer / désactiver, désinstaller uniquement de la liste de FarisMC, restaurer, réanalyser) ; les plugins VST3 sont analysés et chargés via le paquet `pedalboard` intégré. Les plugins d'instrument remplacent le synthétiseur intégré d'une piste mélodique depuis l'inspecteur ; jusqu'à deux plugins d'effet d'insertion par piste via **Plugins → Ajouter un effet…** / **Modifier l'effet…** ou les boutons Ajouter… / Paramètres… / Retirer de l'inspecteur. L'éditeur de chaque plugin expose tous ses paramètres et permet d'enregistrer, rappeler ou supprimer des préréglages par plugin. Les plugins s'exécutent dans un sous-processus de travail isolé : sans plugin l'application fonctionne normalement, et si un plugin plante, manque ou est désactivé, seul ce plugin est contourné pendant que la barre d'état explique ce qui s'est passé — le projet reste éditable et enregistrable.
- **Bibliothèque de médias (v1.0) :** l'onglet **Bibliothèque** du panneau de gauche contient un contenu original en quatre catégories : 9 boucles de batterie, 6 progressions d'accords, 7 clips MIDI et 4 modèles de projet. Écoutez n'importe quel élément, cliquez sur Insérer (ou double-cliquez) pour le placer dans la piste courante, ou faites-le glisser sur le piano roll, la grille de batterie, la vue d'arrangement ou la liste des pistes (les dépôts s'alignent sur la grille ; sur une piste de type incompatible une nouvelle piste adaptée est créée). Les modèles (et vos propres fichiers `.fmc`) démarrent un nouveau projet via **Nouveau depuis un modèle** ou un double-clic. **Importer des médias** copie vos propres fichiers WAV / AIFF / FLAC / MP3 / MIDI / `.fmc` dans la bibliothèque utilisateur `~/Library/Application Support/FarisMC/library/` (affichée sous **Ma bibliothèque**), et le bouton dossier l'ouvre dans le Finder.
- **Horloge MIDI et port virtuel (v1.0) :** **MIDI → Sortie d'horloge MIDI (24 PPQ)** fait de FarisMC un MIDI Clock Master qui envoie Start / Continue / Stop / Song Position Pointer et des impulsions 24 PPQ à toutes les sorties MIDI, en suivant la lecture et les changements de tempo ; **MIDI → Port de sortie MIDI virtuel (FarisMC Out)** crée une source CoreMIDI à laquelle d'autres logiciels peuvent se connecter. Un clavier MIDI externe peut être enregistré en direct dans la piste courante avec la commande d'enregistrement habituelle (R), sans utiliser le piano à l'écran.
- **Ableton Link (v1.0) :** **MIDI → Activer Ableton Link (synchro du tempo)** rejoint une session Link via la liaison `aalink` intégrée et synchronise uniquement le tempo et la phase du tempo (aucun audio n'est transmis) ; le menu MIDI indique si Link est connecté, le tempo et le nombre d'autres participants.
- **Interopérabilité (v1.0) :** **Fichier → Exporter plusieurs pistes MIDI en lot…** écrit le MIDI du projet complet ainsi qu'un fichier MIDI par piste dans un dossier ; **Fichier → Importer plusieurs fichiers MIDI en lot…** fusionne plusieurs `.mid` sous forme de pistes ; **Fichier → Exporter en DAWproject…** exporte un paquet DAWproject 1.0 (`project.xml`, `metadata.xml`, audio intégré dans `audio/`) ouvrable par les logiciels compatibles DAWproject.
- **Packs d'extension déclaratifs (v1.1) :** les packs modernes n'ont plus besoin de Python — un `pack.json` (format 2) plus des échantillons WAV ou un dossier de moteur ONNX suffisent. Deux moteurs sont intégrés : `samples` (échantillons WAV avec correspondance par voyelle ou par nom, transposition depuis la note de référence, mise à l'échelle de vélocité, boucle et limites de tessiture) et `onnx-tts` (moteur Kokoro ONNX + réajustement de hauteur WORLD, mis en cache par parole). L'assistant **Fichier → Créer un pack d'extension…** guide le choix du moteur, des métadonnées et du contenu puis exporte un `.fmcpkg` / `.zip` partageable ; **Fichier → Importer un pack d'extension…** installe immédiatement les packs v2, Python hérités et mixtes (sans redémarrage) — les packs déclaratifs vont dans `~/Library/Application Support/FarisMC/packs/<id>/`, les entrées et chemins dangereux sont refusés ou ignorés, et les packs contenant `extensions/*.py` signalent la présence de scripts exécutables. Le format est décrit dans `extensions/README.md`, des modèles prêts à copier se trouvent dans `packaging/templates/`, et les anciennes extensions Python restent entièrement compatibles.
- **Analyse audio (v1.2) :** **Fichier → Analyse audio…** ouvre une fenêtre à trois onglets entièrement hors-ligne (NumPy + pyworld ; rien n'est envoyé) qui travaille sur un clip audio du projet ou un fichier WAV / AIFF / FLAC / MP3, calcule en arrière-plan et applique les résultats de façon annulable : **Séparation audio** découpe un mix en 2 pistes (voix + accompagnement) ou 4 pistes (voix / batterie / basse / autre) et les ajoute comme pistes audio alignées et/ou exporte des WAV 24 bits ; **Transcription automatique** convertit une mélodie en piste mélodique (séparation préalable des voix en option, sensibilité, quantification 1/16–1/4 ou libre, tessiture, instrument cible et estimation de tonalité) ou la batterie en piste batterie (séparation préalable de la batterie en option → grosse caisse / caisse claire / charleston / autres) ; **Reconnaissance des paroles** détecte les syllabes chantées et classe leurs voyelles (a / e / i / o / u) pour remplir les paroles d'une piste vocale ou de la piste mélodique sélectionnée et exporter un fichier Enhanced LRC.
- **Nettoyage du bruit d'enregistrement (v1.2) :** la fenêtre d'enregistrement comporte une section **Traitement du bruit (périphérique d'enregistrement)** : la prise est nettoyée automatiquement à l'arrêt avec un préréglage de scène — Désactivé, Voix, Parole, Instrument, Ambiance ou Fort — et un réglage d'intensité ; **Optimisation auto** mesure bruit de fond, plage dynamique et ronflement secteur puis règle les paramètres ; **Capturer le bruit ambiant** enregistre 1,5 s de bruit de pièce ; le **Mode pro** ouvre mix sec/traité, bruit de fond adaptatif, taille FFT (1024–4096), liaison stéréo, filtre passe-haut (0–300 Hz, ordre 2–6), suppression du ronflement 50/60 Hz avec nombre d'harmoniques, noise gate (seuil / ratio / attaque / maintien / relâchement / plage), dé-clic et dé-esseur. La vue comparative superpose les formes d'onde Brut et Traité et permet d'écouter Brut, Traité et (en mode pro) le bruit retiré ; la prise traitée est enregistrée en WAV 24 bits, tandis que la surveillance en direct reste brute pour limiter la latence.
- **Chant naturel pour les extensions vocales (v1.2) :** la voix neuronale et la voix réelle rendent désormais des phrases entières au lieu d'assembler note par note : les paroles continues sont synthétisées une fois par phrase avec les bornes de mots issues des horodatages de tokens (Kokoro) ou d'un DTW de préfixe (moteur ONNX), puis recalées sur les durées des notes selon la saillance par trame (plus de temps aux voyelles, fermetures et silences entre mots compressés), avec des glissades de hauteur gaussiennes d'environ 60 ms, une légère chute d'attaque, un vibrato qui apparaît et s'estompe sur les notes longues, une sonie lissée entre les notes, un souffle haute fréquence maîtrisé et une résonance finale naturelle ; un choix automatique de registre place la voix dans sa zone confortable, les timbres duo ajoutent un fond de chœur doux, et `pack.json` accepte désormais `speed` / `phrase_speed`. Une nouvelle API de phrase `phrase_render` (`PhraseNote`) permet de brancher des modèles de chant dédiés. La démo originale multivoix `examples/星光回声_原创多人声.fmc` (voix neuronales féminine / masculine, voix réelle et chœur, 96 BPM, 16 mesures, avec export WAV) est fournie dans **Fichier → Projets d'exemple**.
- **Projets :** ouvrir / enregistrer `.fmc`, importer un projet (fusionner les pistes), fichiers récents (8), sauvegarde automatique et récupération après plantage.
- **Apparence :** thème clair / sombre / suivre le système ; textes de l'interface, infobulles, boîtes de dialogue, menus et noms de batterie traduits en six langues (简体中文, English, العربية, Deutsch, Français, Español) ; l'arabe bascule en disposition de droite à gauche.
- **Icônes :** icônes linéaires Lucide (ISC) rendues à l'exécution pour correspondre à la couleur de premier plan du thème.
- **Projet d'exemple :** `examples/柠檬风味_原创钢琴曲.fmc` — un arrangement complet de 24 mesures avec un couplet en voix masculine anglaise, une section rap en japonais, des chœurs de fond, des traductions chinoises par mesure, un fichier `.lrc` bilingue et un document de paroles / traduction ; plusieurs variantes de voix l'accompagnent, ainsi que la démo originale multivoix `examples/星光回声_原创多人声.fmc` (16 mesures, 96 BPM, voix neuronales féminine / masculine, voix réelle et chœur, avec export WAV). Dans le DMG, ils sont intégrés à l'application — ouvrez-les via **Fichier → Projets d'exemple**.
- **Extensions :** les extensions de voix / d'instruments se trouvent dans `~/Library/Application Support/FarisMC/extensions/`, et le dossier intégré `assets/extensions/` de l'application est chargé automatiquement aussi (les copies utilisateur sont prioritaires). Le dossier `extensions/` du dépôt contient les trois extensions intégrées au DMG : `macos_voice.py` (macOS `say`), `sing_voice.py` (voix réelle + réglage de hauteur WORLD) et `neural_voice.py` (voix neuronale Kokoro-82M + WORLD). Voir [`extensions/README.md`](extensions/README.md).
- **Rampes de tempo visuelles :** dans **Arrangement → Carte du tempo et de la signature rythmique…**, réglez la position de départ de chaque nœud par mesure et temps dans la mesure (n'importe quel temps du morceau, pas seulement les débuts de mesure), choisissez **Maintien**, **Linéaire** ou **Entrée/sortie douce** et suivez la courbe BPM en direct sur la grille des mesures ; lecture, tête de lecture, boucle, exports WAV et MIDI suivent la rampe, et l’export MIDI écrit des événements de tempo denses pendant les rampes.
- **Positions de nœuds de tempo précises au temps près (v1.3.2) :** la **Position de début** de la carte de tempo combine une case mesure et une case temps (précision 0,01 temps, pas de 0,25 temps, plafonné à la longueur de la mesure), pour que les changements de tempo commencent sur n'importe quel temps du morceau et non seulement aux débuts de mesure ; la courbe, la lecture, la boucle, les exports WAV / MIDI et les éditions de mesures suivent la position fractionnaire.
- **Plus de formats d'export et boîte de progression (v1.3.3) :** **Export Audio** propose désormais **WAV, FLAC, AIFF, OGG Vorbis et MP3** ; MP3 et OGG offrent 128 / 192 / 256 / 320 kbps, FLAC et AIFF 16/24 bits avec dithering TPDF. Les exports audio et stems affichent une **boîte de progression** modale avec pourcentage, étape en cours et bouton **Annuler** (ou Échap) ; annuler arrête le rendu et supprime les fichiers temporaires, le fichier de destination étant toujours remplacé atomiquement.
- **Onglets d'enregistrement Simple / Pro et boutons rotatifs (v1.3.4) :** **Enregistrer de l'audio…** sépare les réglages courants dans l'onglet **Simple** des paramètres fins de réduction du bruit et de l'écoute du résidu dans l'onglet **Pro** (fini le volet **Plus d'options** et la case **Mode pro**) ; chaque paramètre de bruit est un bouton rotatif avec une case de valeur modifiable (glisser, Maj pour des pas fins, molette, Ctrl+molette pour des pas plus grands, flèches, saisie directe, double-clic pour réinitialiser), le préréglage / l'activation / la réduction restent synchronisés entre les onglets, et la dérive de hauteur par note du macro **Natural** est plafonnée à ±3 cents pour garder piano et guitare naturels.
- **Automatisation en douceur :** le **Mode d'interpolation** de l’éditeur d’**Automatisation** ajoute **Entrée/sortie douce**, qui trace des courbes en S entre les points de contrôle ; la lecture et l’export utilisent les mêmes valeurs smoothstep.
- **Compensation de latence des plugins et dither :** la latence des plugins est mesurée automatiquement (latence déclarée AU, réponse impulsionnelle VST3) puis compensée dans les chaînes d’insertion et les plugins d’instrument ; l’export WAV 16/24 bits applique par défaut un dither TPDF déterministe (case décochable dans la boîte d’export, désactivé en 32 bits flottant et MP3).
- **Réverbération à convolution et sampler plus doux :** la réverbération intégrée est une réponse impulsionnelle de convolution stéréo à deux bandes avec premières réflexions clairsemées ; le sampler rééchantillonne par interpolation cubique Catmull-Rom pour des transpositions plus propres.
- **Correspondance à une référence de mastering :** dans **Fichier → Mastering…**, sous **Correspondance de référence**, chargez un fichier de référence (WAV / AIFF / FLAC / MP3), comparez après analyse en arrière-plan les spectres du mix et de la référence sur le graphique, puis appliquez en un clic les gains EQ graves / médiums / aigus et la cible de loudness proposés.
- **Montage de prises multiples :** clic droit sur un clip audio → **Enregistrer une nouvelle prise (depuis le début du clip)…** pour enregistrer pendant la lecture, puis **Montage de prises / Gérer…** : faites glisser sur chaque ligne de prise pour choisir quelle prise joue sur chaque plage (aimantation 1/16, 1/8, 1/4 de temps, une mesure ou aucune), clic droit sur une section du montage pour restaurer l’audio d’origine ; la timeline surligne en doré les formes d’onde des prises et les plages utilisées. Les prises et le montage restent alignés après découpage, rognage, copie et suppression de mesures et sont enregistrés avec le projet (fichiers de prise manquants relocalisables, « Collecter les fichiers » les inclut) ; annuler supprime la nouvelle prise.
- **Automatisation Bézier :** l’**Interpolation** de l’éditeur d’**Automatisation** ajoute **Bézier** avec deux poignées déplaçables par segment ; lecture et export suivent la même courbe cubique, et les poignées restent attachées quand on ajoute, déplace ou supprime des points.
- **Écoute à faible latence :** dans **Enregistrer de l'audio…**, cochez **Écoute d'entrée** et choisissez le **Tampon d’écoute** : **Faible latence (16 ms)** (par défaut), **Standard (32 ms)** ou **Stable (64 ms)** ; l’entrée circule en blocs de 128 échantillons dans un tampon de gigue borné avec un fondu de 64 échantillons sans clic, et est rééchantillonnée en douceur en temps réel si la fréquence du périphérique diffère du projet.
- **Export suréchantillonné :** la boîte d’export ajoute **Suréchantillonnage** (Désactivé / 2× / 4×) pour l’export WAV, les stems et l’analyse avant export — le mix est suréchantillonné pour la limitation true-peak puis reconverti par un rééchantillonneur FFT anti-repliement pour des aigus plus propres ; désactivé pour le MP3.
- **Variation naturelle par note (v1.3.1) :** le groupe **Instrument Parameters** de l'inspecteur ajoute **Natural** (0–100 %, 0 % par défaut = désactivé) — une variation déterministe par note de hauteur (jusqu'à ±3 cents depuis la v1.3.4), niveau (±1–3 dB), brillance, longueur de résonance et un peu de bruit d'attaque, pour que les notes répétées du guzheng, du pipa, du piano, de la guitare et d'autres instruments ne sonnent plus identiques ; enregistré par piste dans le projet.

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
- **Extensions :** le DMG inclut déjà `macos_voice.py` et `sing_voice.py`, donc les voix système et les voix réelles sont disponibles dès l'installation, sans aucune étape supplémentaire ; `neural_voice.py` est également inclus et fonctionne dès que le moteur léger est installé en un clic via **Fichier → Télécharger le moteur de voix neuronale…** (environ 121 Mo ; le même zip peut aussi être importé manuellement via Fichier → Importer un pack d'extension…) ; dans un checkout des sources avec `kokoro` (PyTorch), le modèle en processus est utilisé à la place. Pour ajouter ou remplacer des extensions vous-même, exécutez `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"`, copiez-y des fichiers de `extensions/`, puis redémarrez FarisMC (les copies utilisateur priment sur les copies intégrées ; la variable `FARISMC_EXTENSIONS_DIR` limite l'analyse à ce seul dossier). Les instruments d'extension apparaissent à la fin des listes d'instruments. Une extension qui échoue est journalisée et ne fait jamais planter l'application ; les pistes utilisant un instrument d'extension reviennent à Electric Piano Vous pouvez aussi importer un pack de voix `.zip` directement via **Fichier → Importer un pack d'extension…** (installé dans votre dossier d'extensions utilisateur et rechargé immédiatement, sans redémarrage ; une extension de même nom remplace la copie intégrée) ; `uv run python packaging/build_voice_pack.py` génère des packs partageables pour les trois extensions (`dist/FarisMC-voice-pack-neural-<version>.zip` et `dist/FarisMC-voice-pack-bundle-<version>.zip`), et `uv run python packaging/build_neural_runtime.py` construit `dist/FarisMC-voice-pack-neural-runtime.zip` — le pack autonome avec Python 3.12 relocalisable + modèle ONNX Kokoro (environ 121 Mo), installé dans `~/Library/Application Support/FarisMC/runtimes/neural/`. si l'extension est supprimée. Voir [`extensions/README.md`](extensions/README.md).

## Structure du projet

```text
src/farismc/__init__.py   Entry point (first-run language choice, startup)
src/farismc/i18n.py       UI translations for six languages
src/farismc/ui/           Main window, editors, mixer, arrangement, dialogs, library, pack wizard and plugin windows
src/farismc/plugins.py    AU / VST3 plugin scan, registry, presets and host client
src/farismc/au.py         macOS Audio Unit hosting (AudioToolbox)
src/farismc/plugin_worker.py Isolated plugin worker subprocess
src/farismc/library.py    Built-in asset library and user library
src/farismc/midi_clock.py MIDI clock output and virtual MIDI port
src/farismc/link_sync.py  Ableton Link beat sync
src/farismc/dawproject.py DAWproject 1.0 export
src/farismc/voice_packs.py Declarative extension packs (pack.json v2) and built-in samples / ONNX-TTS engines
src/farismc/audio_analysis.py Offline stem separation, melody / drum transcription, lyric vowel recognition
src/farismc/audio_cleanup.py Recording noise cleanup (spectral reduction, noise gate, hum notch, de-click, de-ess)
src/farismc/assets/       Icons, choir samples and Lucide icon set
packaging/                DMG build scripts, extension pack templates and installation notes
extensions/               Extensions vocales intégrées (incluses dans le DMG)
examples/                 Example projects, lyrics and audio exports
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
- **aalink** ([aalink](https://pypi.org/project/aalink/), GPL-3.0-or-later) — liaison Python pour Ableton Link utilisée pour la synchronisation du tempo et de la phase.
- **pedalboard** ([pedalboard](https://pypi.org/project/pedalboard/), GPL-3.0) — hébergement de plugins VST3 utilisé par le worker de plugins.