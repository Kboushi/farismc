# FarisMC

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | **Deutsch** | [Français](README.fr.md) | [Español](README.es.md)

<img src="https://raw.githubusercontent.com/Kboushi/farismc/main/src/farismc/assets/icon.png" width="120" alt="FarisMC-Symbol">

FarisMC ist eine lokale Desktop-Musik-App für macOS, entwickelt mit Python, PySide6 und NumPy. Sie läuft nativ auf Apple-Silicon-Macs und enthält eine vollständige Oberfläche in sechs Sprachen: 简体中文, English, العربية (von rechts nach links), Deutsch, Français und Español. Beim ersten Start wählen Sie die Oberflächensprache (Ihre macOS-Sprache ist vorausgewählt); Sie können sie jederzeit unter **Ansicht → Sprache** wechseln, und die App merkt sich Ihre Auswahl.

## Screenshots

![FarisMC-Hauptfenster: Spuren, Piano Roll, Liedtext, Velocity-Spur und Instrumenten-Inspektor](docs/images/main-window.png)

![Arrangement-Ansicht: Clips, Abschnitte und Marker über ein 24-Takt-Lied](docs/images/arrangement-view.png)

![Mixer: Kanalzüge, Bus, Hall- und Delay-Returns, Master-Limiter und Pegelanzeigen](docs/images/mixer-view.png)

## Dokumentation

- **Online-Handbuch** (standardmäßig auf Englisch, Sprache in der Kopfzeile umschaltbar): <https://kboushi.github.io/farismc/>
  - [简体中文](https://kboushi.github.io/farismc/zh/) · [العربية](https://kboushi.github.io/farismc/ar/) · [Deutsch](https://kboushi.github.io/farismc/de/) · [Français](https://kboushi.github.io/farismc/fr/) · [Español](https://kboushi.github.io/farismc/es/)
- **Downloads:** <https://github.com/Kboushi/farismc/releases>

## Herunterladen und installieren

Laden Sie die neueste Version herunter: [FarisMC-Releases](https://github.com/Kboushi/farismc/releases/latest).

1. Öffnen Sie `FarisMC-<version>-arm64.dmg`. Das Installationsfenster ist auf Englisch: Ziehen Sie **FarisMC** auf den Ordner **Applications** (Programme) und werfen Sie anschließend das Disk-Image aus.
2. Starten Sie FarisMC über Launchpad oder den Ordner Programme.
3. Wählen Sie beim ersten Start Ihre Oberflächensprache aus der Liste (Ihre macOS-Sprache ist vorausgewählt). Sie können sie später unter **Ansicht → Sprache** ändern.

Wenn macOS eine Warnung wie **„Apple konnte nicht überprüfen, ob ‚FarisMC‘ frei von Malware ist …“** anzeigt, klicken Sie auf **Fertig** (nicht auf **In den Papierkorb**). Das liegt daran, dass die App ad-hoc signiert und nicht von Apple notarisiert ist – nicht daran, dass Malware erkannt wurde. Wenn sich FarisMC im Ordner Programme befindet, führen Sie im Terminal den folgenden Befehl aus, um das Quarantäne-Attribut zu entfernen, und öffnen Sie die App anschließend erneut:

```bash
xattr -dr com.apple.quarantine /Applications/FarisMC.app
```

Erfordert einen Mac mit Apple Silicon (M1/M2/M3/M4, arm64) und macOS 13 oder neuer.

## Aus dem Quellcode starten

```bash
uv sync
uv run farismc                                # open an empty project
uv run farismc path/to/project.fmc            # open a project on startup
uv run farismc path/to/song.mid               # open a MIDI file (same as File → Import MIDI…)
FARISMC_LANGUAGE=de uv run farismc            # temporary UI language: zh / en / ar / de / fr / es
```

`uv` verwendet automatisch Python 3.15 wie in `.python-version` angegeben.

## DMG erstellen

```bash
zsh packaging/build_dmg.sh
```

Das Skript verwendet PyInstaller, um eine eigenständige `dist/FarisMC.app` zu erstellen (mit gebündeltem Python, PySide6, NumPy, PortAudio, den Chor-Samples, pyworld, den drei Sprach-Erweiterungen und den Beispielprojekten), und erstellt dann mit `hdiutil` die Datei `dist/FarisMC-<version>-<arch>.dmg` mit einem Installationsfenster, in dem Sie FarisMC per Drag & Drop in den Ordner Programme ziehen. Geben Sie das DMG an andere weiter – in den Ordner Programme ziehen und fertig: Systemstimmen, echte Stimmen und die Beispiele unter **Datei → Beispielprojekte** funktionieren sofort.

## Funktionen

- **Melodiespuren:** Bearbeitung im Klavierrollen-Editor mit 34 Instrumenten (E-Piano, Synth-Lead, Bass, Flächen-Pad, Zupfklang (Pluck), Glocke, Orgel, Verzerrtes Lead, Gesangsstimme (Vocal), Männliche Gesangsstimme (Male Vocal), Violine, Cello, Streicherensemble, Harfe, Querflöte, Klarinette, Saxophon, Trompete, Waldhorn, Tuba, Akustisches Klavier, Cembalo, Marimba, Xylophon, Glockenspiel, Röhrenglocken und mehr).
- **Gesang und Songtext:** Das Instrument Gesangsstimme (Vocal) singt englische Silben als Songtext mit integrierten menschlichen Chor-Vokalsamples (ah/eh/ee/oh/oo) und Legato-Phrasierung (35-ms-Überblendungen zwischen Silben); das Instrument Männliche Gesangsstimme (Male Vocal) ist eine formantsynthetisierte Männerstimme, die sich für Rap eignet. Beide akzeptieren englische Silben und japanische Kana (ein Kana pro Note, z. B. き み を お も う); der Songtext erscheint an den Noten im Klavierrollen-Editor.
- **Songtext-Editor:** Songtext-Panel mit Farbverlauf unterhalb des Editors, das während der Wiedergabe die vorherige / aktuelle / nächste Zeile anzeigt; Hintergrundgesang in Klammern wie `(ooh)` oder `(ah)`; kombinierter Gesang, wenn mehrere Noten oder Spuren im selben Takt singen; Übersetzungen pro Takt; eine Songtexttabelle pro Takt mit Silbenzählung, Anhören pro Takt sowie Import / Export von Enhanced LRC.
- **Synchronisierter Songtext (LRC):** `src/farismc/lrc.py` erzeugt Standard-LRC / Enhanced LRC (Zeilen-Zeitstempel, Wort-Zeitstempel, zweisprachige Übersetzungszeilen, `[ti:] [ar:] [length:] [offset:]`-Tags); der Songtext-Editor importiert und exportiert `.lrc` (UTF-8 / GB18030).
- **Drum-Spuren:** Step-Sequenzer-Drummaschine mit Rechtsklick „Takt N kopieren nach…“.
- **Effekte pro Spur:** Keine / Delay / Reverb sowie Lautstärke, Panorama, Stummschalten und Solo.
- **Mixer (v0.5):** ein Kanalzug pro Spur (EQ- / COMP-Schalter, M / S, Panorama, vertikaler Fader mit dB-Anzeige, Effektauswahl) und ein Master-Kanalzug mit Limiter.
- **Dreiband-EQ:** Low-Shelf (40–500 Hz), Mid-Peak (200–8000 Hz, Q 0.3–4.0), High-Shelf (2–12 kHz), ±18 dB, einzeln schaltbar.
- **Kompressor:** Schwellenwert −48–0 dB, Kompressionsverhältnis 1–20:1, Attack 1–200 ms, Release 20–1000 ms, Makeup-Gain 0–24 dB, 6-dB-Soft-Knee.
- **Master-Limiter:** standardmäßig eingeschaltet; begrenzt Spitzen über −1.9 dBFS sanft, sodass der Ausgang unter 0 dBFS bleibt.
- **Busse und Returns (v0.6):** bis zu 8 Bus-Spuren mit eigener Lautstärke, eigenem Panorama, EQ, Kompressor und Effekt; zwei Return-Spuren (Reverb / Delay), gespeist über Sends pro Spur (Pre / Post, −∞–0 dB); Effekt-Mix pro Spur.
- **Sidechain-Kompression (v0.6):** Wählen Sie eine Sidechain-Quellspur und einen Sidechain-Hochpassfilter (aus oder 80–300 Hz); die Quelle wird nur zur Erkennung verwendet und gelangt nie in das Ausgangssignal.
- **Mix-Presets (v0.6):** fünf EQ-Presets und fünf Kompressor-Presets (Linear / Gesang / Schlagzeug / Bass / Klavier).
- **Automationskurven (v0.6):** Automatisieren Sie Lautstärke, Panorama, EQ-Verstärkungen, Kompressor-Schwellenwert, Effekt-Mix und Master-Lautstärke über die Zeit mit linearer oder Halte-Interpolation und Einrasten am Raster; die exportierte WAV-Datei folgt der Automation.
- **Clips (v0.7):** Spuren sind in benannte, farbige Clips auf einem Taktraster organisiert; Clips können an jeden Takt gezogen, an beiden Kanten gekürzt, dupliziert, gelöscht, geloopt (ein kurzes Muster wiederholen, um den Clip zu füllen), umbenannt und neu eingefärbt werden.
- **Arrangement-Ansicht (v0.7):** Zeitachsen-Übersicht für das ganze Stück (Spuren × Takte), die jeden Clip, jede Abschnittsmarkierung, den Loop-Bereich und den Abspielkopf anzeigt; Clips zum Verschieben ziehen (Alt+Ziehen zum Duplizieren), Kanten zum Kürzen ziehen, Doppelklick auf einen Clip springt an dieser Stelle in den Klavierrollen-Editor, Klick auf eine leere Stelle setzt die Wiedergabeposition, Ziehen auf dem Taktlineal wählt einen Taktbereich aus, Zoom mit ⌘= / ⌘- und automatisches Mitführen des Abspielkopfs.
- **Abschnitte und Markierungen (v0.7):** Abschnittsmarkierungen für Strophe / Refrain / Mittelteil / Zwischenspiel / Nachspiel / Benutzerdefiniert an jedem Takt hinzufügen; sie werden oben in der Arrangement-Ansicht angezeigt. Den Loop-Bereich mit einem Klick auf einen Abschnitt festlegen.
- **Tempo- und Taktart-Map (v0.7):** bis zu 8 Tempoknoten (40–240 BPM) und Taktartwechsel (4/4, 3/4, 2/4, 5/4, 6/4); die Umrechnung Schlag → Sekunden erfolgt abschnittsweise integriert, sodass Wiedergabe, Abspielkopf, Loop, WAV-Export und MIDI-Export alle der Map folgen; ältere Projekte ohne Map verhalten sich genau wie mit festem BPM.
- **Struktur-Operationen (v0.7):** Takte auf dem Lineal auswählen, um sie spurenübergreifend zu kopieren / einzufügen / einzusetzen / zu löschen / zu verschieben, und die gesamte Songstruktur verdoppeln / halbieren – alle Schritte sind rückgängig machbar.
- **Markierungsfenster (v0.7):** eine Liste aller Abschnitte zum Anspringen, Umbenennen, Umordnen, Festlegen als Loop oder Löschen; der MIDI-Export enthält Marker-Meta-Events.
- **Kanal-Pegelanzeigen (v0.6):** vertikale Peak- + RMS-Pegelanzeigen an jedem Kanal-, Bus-, Return- und Master-Kanalzug, mit 3 Sekunden gehaltenem Clipping und einem Mix-Reset per Klick (↺).
- **Aufnahme (R):** startet die Wiedergabe und nimmt Noten des virtuellen Klaviers in der aktuellen Melodiespur auf (legt eine Spur „Aufnahme N“ an, wenn eine Drum-Spur ausgewählt ist), optional mit 1/16-Quantisierung.
- **Mehrfachauswahl und Zwischenablage:** Shift+Klick, Shift+Ziehen für die Rahmenauswahl, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, gemeinsames Ziehen und Löschen.
- **Anschlagstärke bearbeiten:** Anschlagstärke-Leiste (ein-/ausblenden), numerische Anschlagstärke und gängige Presets.
- **Spurverwaltung:** Hinzufügen, Duplizieren, nach oben / unten verschieben, Umbenennen, Löschen (bis zu 16 Spuren).
- **MIDI:** Export (SMF Type 1, ein Kanal pro Spur, Drums auf Kanal 10, 480 PPQ) und Import (`.mid` als Spuren oder eine `.mid`-Datei auf das App-Symbol ziehen); Eingabe über externe MIDI-Tastaturen per CoreMIDI mit Hot-Plug-Aktualisierung.
- **Audiospuren und Aufnahme (v0.8):** Audiospur anlegen, Eingabegerät, Kanäle und 44,1 / 48 kHz wählen, während der Wiedergabe mit Eingangsmithören und Pegelanzeige aufnehmen und einen Wellenform-Clip auf der Zeitachse erhalten; macOS fragt beim ersten Einsatz mit Erklärung nach der Mikrofonberechtigung.
- **Audioimport und -bearbeitung (v0.8):** WAV / AIFF importieren (FLAC / MP3 mit optionalem soundfile); Wellenform-Clips lassen sich verschieben, an beiden Kanten kürzen, teilen, duplizieren, stummschalten, ein-/ausblenden, in dB verstärken, zoomen und einrasten; WSOLA-Zeitdehnung (0,5×–2,0×) und Tonhöhenänderung (±12 Halbtöne) pro Clip funktionieren unabhängig oder folgen dem Projekt-BPM.
- **Export, Stems und Mastering (v0.8):** WAV-Export als 16 / 24-Bit-PCM oder 32-Bit-Float mit 44,1 / 48 / 96 kHz, ganzes Stück / Loop / Auswahl, mit Analyse von Spitzenpegel, True Peak und LUFS vor dem Export; Stems schreiben eine WAV pro Spur plus die Summe in einen Ordner mit Projektnamen; MP3-Export nutzt ein installiertes ffmpeg / lame; die Mastering-Kette umfasst Master-EQ, Bus-Kompressor, Brickwall-Limiter (Grenze −6 bis −0,1 dBFS) und Loudness-Ziele (−14 / −16 / −23 LUFS), der True Peak liegt immer ≤ 0 dBTP.
- **Audioprojektdateien (v0.8):** `.fmc` verweist per relativem Pfad auf externe Audiodateien und bietet beim Öffnen an, fehlende Dateien zu suchen; automatisches Speichern kopiert kein Audio; **Datei → Dateien sammeln und speichern unter…** packt Projekt und Audio in einen Ordner.
- **MIDI-Performance-Controller (v0.9):** Pitch Bend auf Notenebene (±2 Halbtöne, editierbare Kurvenpunkte), Modulation (CC1), Kanal-CCs und Aftertouch; der Klavierrollen-Editor erhält Bend- und Modulationsspuren zum Zeichnen von Kurven; Pitch Bend / Modulation eines externen MIDI-Keyboards werden bei der Aufnahme mitgeschnitten; alle Controller wirken bei Wiedergabe und Export.
- **Rhythmus- und Quantisierungswerkzeuge (v0.9):** Swing (50–75 % auf Achtel- oder Sechzehntelnoten), Groove-Vorlagen (aus Noten extrahieren oder integriert), Quantisierungsstärke 0–100 % und Humanize (zufällige Abweichungen bei Timing / Anschlag / Länge); anwendbar auf ausgewählte Takte oder die ganze Spur, jederzeit rückgängig zu machen.
- **Arpeggiator (v0.9):** Arpeggiator pro Spur (Up / Down / UpDown / Random / As Played) mit 1/8–1/32-Schritten, Gate und Oktavbereich; gehaltene Akkorde werden automatisch entfaltet und wirken sofort bei Wiedergabe und Export.
- **Akkord- und Tonleiterhilfen (v0.9):** Tonleiter-Sperre (Dur, Moll, Pentatonik, harmonisch Moll, Dorisch, Mixolydisch, Blues) graut Tasten außerhalb der Tonleiter in der Klavierrolle aus; der Akkord-Editor speichert Akkordmarkierungen pro Takt, bietet gängige Akkord-Presets und füllt einen Akkord per Klick ein; MIDI- / Audio-Export muss der Tonleiter nicht folgen.
- **Instrumenten-Inspektor und Sampler (v0.9):** Bei Auswahl einer Melodiespur lassen sich im Inspektor die Synth-Makros (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Mix) einstellen, die im Rendern wirken und mit dem Projekt gespeichert werden; das Instrument „Sampler“ lädt WAV- / AIFF-Samples, verteilt sie über einen Tonhöhenbereich und speichert Grundton, Loop-Punkte und einen relativen Pfad (fehlende Samples lassen nur diese Spur stumm).
- **Projekte:** `.fmc` öffnen / speichern, Projekt importieren (Spuren zusammenführen), zuletzt geöffnete Dateien (8), automatisches Speichern und Wiederherstellung nach einem Absturz.
- **Darstellung:** Farbschema Hell / Dunkel / Systemeinstellung folgen; Oberflächentexte, Tooltips, Dialoge, Menüs und Drum-Namen in sechs Sprachen übersetzt (简体中文, English, العربية, Deutsch, Français, Español); Arabisch wechselt auf ein Rechts-nach-links-Layout.
- **Symbole:** Lucide-Liniensymbole (ISC), die zur Laufzeit passend zur Vordergrundfarbe des Themes gerendert werden.
- **Beispielprojekt:** `examples/柠檬风味_原创钢琴曲.fmc` – ein vollständiges 24-Takt-Arrangement mit englischer Strophe der männlichen Gesangsstimme, japanischem Rap-Abschnitt, Hintergrundgesang, chinesischen Übersetzungen pro Takt, einer zweisprachigen `.lrc`-Datei und einem Songtext-/Übersetzungsdokument; daneben liegen mehrere Stimmvarianten. Im DMG sind sie in die App eingebaut – öffnen Sie sie über **Datei → Beispielprojekte**.
- **Erweiterungen:** Gesangs- und Instrumenten-Erweiterungen liegen in `~/Library/Application Support/FarisMC/extensions/`, außerdem wird der mitgelieferte Ordner `assets/extensions/` der App automatisch geladen (Kopien im Benutzerordner haben Vorrang). Der Ordner `extensions/` im Repository enthält die drei im DMG enthaltenen Erweiterungen: `macos_voice.py` (macOS `say`), `sing_voice.py` (echte Stimme + WORLD-Tonhöhenanpassung) und `neural_voice.py` (neuronale Stimme Kokoro-82M + WORLD). Siehe [`extensions/README.md`](extensions/README.md).

## Tastenkürzel

| Tastenkürzel | Aktion |
| --- | --- |
| Space | Wiedergabe / Pause |
| R | Aufnahme starten / beenden |
| Return | Zum Anfang springen |
| ⌘N / ⌘O / ⌘S / ⇧⌘S | Neu / Öffnen / Speichern / Speichern unter |
| ⌘E | WAV exportieren |
| ⇧⌘I | Projekt importieren (Spuren zusammenführen) |
| ⌘Z / ⇧⌘Z | Rückgängig / Wiederholen |
| Delete / Backspace | Ausgewählte Noten / Drum-Schläge löschen |
| ⌘A / ⌘C / ⌘V / ⌘X / ⌘D | Alles auswählen / Kopieren / Einfügen / Ausschneiden / Duplizieren |
| L / M | Loop / Metronom |
| ⌘= / ⌘− | Zeitleiste vergrößern / verkleinern |
| A W S E D F T G Y H U J K | Virtuelles Klavier (C bis hohes C) |
| Z / X | Virtuelles Klavier eine Oktave tiefer / höher |
| Esc | Aktuelles Ziehen abbrechen / Auswahl aufheben |

## Projekte, MIDI und Erweiterungen

- **Projekt importieren:** Datei → Projekt importieren (Spuren zusammenführen)… (⇧⌘I) führt ein anderes `.fmc`-Projekt mit dem aktuellen zusammen; ist das aktuelle Projekt leer, übernimmt es das andere Projekt vollständig.
- **MIDI-Export:** Datei → MIDI exportieren… schreibt SMF Type 1, 480 PPQ, mit Tempo, Taktart, Spurnamen und GM-Programmen; ein Kanal pro Spur und Drums auf GM-Kanal 10.
- **MIDI-Import:** Datei → MIDI importieren… (oder eine `.mid`-Datei im Öffnen-Dialog auswählen oder einen `.mid`-Pfad auf der Befehlszeile angeben). Melodienoten werden anhand des GM-Programms auf integrierte Instrumente abgebildet, der Drum-Kanal wird auf 24 Drum-Parts abgebildet, und Noten außerhalb des gültigen Bereichs oder unbekannte Noten werden übersprungen; die Anzahl wird angezeigt. Bei einem leeren Projekt wird die Datei übernommen; andernfalls werden Spuren angehängt (rückgängig machbar).
- **Externe MIDI-Tastatur:** macOS CoreMIDI, ohne dass ein Treiber benötigt wird. Aktivieren Sie sie unter **MIDI-Eingang → Externen MIDI-Eingang aktivieren**; der Schalterzustand wird gespeichert.
- **Erweiterungen:** Das DMG enthält bereits `macos_voice.py` und `sing_voice.py`, daher sind die Systemstimmen und echten Stimmen sofort nach der Installation ohne weitere Schritte nutzbar; `neural_voice.py` ist ebenfalls enthalten und funktioniert, sobald die schlanke Laufzeit per Klick über **Datei → Neuronale Stimmen-Laufzeit herunterladen…** installiert ist (ca. 121 MB; dieselbe Zip lässt sich auch manuell über Datei → Stimm-Paket importieren… einspielen); in einem Quellcode-Checkout mit `kokoro` (PyTorch) wird stattdessen das In-Process-Modell verwendet. Um selbst Erweiterungen hinzuzufügen oder zu ersetzen, `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"` ausführen, Dateien aus `extensions/` dorthin kopieren und FarisMC neu starten (Benutzerkopien haben Vorrang vor integrierten; mit `FARISMC_EXTENSIONS_DIR` wird nur dieses Verzeichnis gescannt). Erweiterungsinstrumente erscheinen am Ende der Instrumentenlisten. Eine fehlgeschlagene Erweiterung wird protokolliert und bringt die App nie zum Absturz; Spuren, die ein Erweiterungsinstrument verwenden, fallen auf E-Piano zurück, Außerdem lassen sich Stimmpakete (`.zip`) direkt über **Datei → Stimm-Paket importieren…** importieren (werden in den Benutzer-Erweiterungsordner installiert und sofort ohne Neustart neu geladen; gleichnamige Erweiterungen ersetzen die integrierten Kopien); `uv run python packaging/build_voice_pack.py` erzeugt teilbare Pakete für die drei Erweiterungen (`dist/FarisMC-voice-pack-neural-<Version>.zip` und `dist/FarisMC-voice-pack-bundle-<Version>.zip`), und `uv run python packaging/build_neural_runtime.py` baut `dist/FarisMC-voice-pack-neural-runtime.zip` – das eigenständige Laufzeitpaket mit portablem Python 3.12 + ONNX-Kokoro-Modell (ca. 121 MB), das nach `~/Library/Application Support/FarisMC/runtimes/neural/` installiert wird. wenn die Erweiterung entfernt wurde. Siehe [`extensions/README.md`](extensions/README.md).

## Projektstruktur

```text
src/farismc/__init__.py   Entry point (first-run language choice, startup)
src/farismc/i18n.py       UI translations for six languages
src/farismc/ui/           Main window, editors, mixer, arrangement, dialogs
src/farismc/assets/       Icons, choir samples and Lucide icon set
packaging/                DMG build scripts and installation notes
extensions/               Mitgelieferte Sprach-Erweiterungen (im DMG enthalten)
examples/                 Example project, lyrics and audio exports
docs/                     Online manual source (GitHub Pages)
```

## Lizenzen

- **FarisMC** — Apache License 2.0.
- **Lucide-Symbole** (v0.544.0, ISC) — SVG-Dateien in `src/farismc/assets/icons/`, siehe [`src/farismc/assets/icons/LICENSE.txt`](src/farismc/assets/icons/LICENSE.txt).
- **Chor-Samples** (CC BY 4.0) — `src/farismc/assets/choir/` enthält menschliche Chor-Vokalsamples von AgentSound **vocalset-choir**, abgeleitet vom VocalSet-Datensatz:

  > Choir samples derived from VocalSet (Wilkins, Seetharaman, Wahl, Pardo 2018), CC BY 4.0, https://doi.org/10.5281/zenodo.1442513

  CC BY 4.0 erlaubt die kommerzielle Nutzung, die oben genannte Namensnennung muss jedoch in öffentlichen Releases beibehalten werden (einschließlich mit dieser Software exportierter Musik). FarisMC hat die Samples gekürzt, in Mono gemischt und in der Lautheit angeglichen; siehe [`src/farismc/assets/choir/ATTRIBUTION.txt`](src/farismc/assets/choir/ATTRIBUTION.txt).
- **WORLD-Vocoder** (über [pyworld](https://github.com/JeremyCCHsu/Python-Wrapper-for-World-Vocoder), MIT; WORLD selbst steht unter der modifizierten BSD-Lizenz der HTS Working Group) — Tonhöhenanpassung für die Erweiterungen „echte Stimme“ und „neuronale Stimme“.
- **Kokoro-82M** ([hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), Apache-2.0) — Sprachmodell für die Erweiterung „neuronale Stimme“; die Gewichte werden bei der ersten Nutzung heruntergeladen.
- **macOS-`say`-Stimmen** — die Erweiterung für echte Stimme nutzt die Sprachsynthese des Systems (es sind keine Stimmdaten enthalten); exportiertes Audio unterliegt Apples Lizenzbedingungen für Systemstimmen.
