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

Das Skript verwendet PyInstaller, um eine eigenständige `dist/FarisMC.app` zu erstellen (mit gebündeltem Python, PySide6, NumPy, PortAudio, den Chor-Samples, pyworld, den drei Sprach-Erweiterungen, der Ableton-Link-Bindung (`aalink`), der VST3-Host-Bindung (`pedalboard`), dem Plugin-Worker und den Beispielprojekten), und erstellt dann mit `hdiutil` die Datei `dist/FarisMC-<version>-<arch>.dmg` mit einem Installationsfenster, in dem Sie FarisMC per Drag & Drop in den Ordner Programme ziehen. Geben Sie das DMG an andere weiter – in den Ordner Programme ziehen und fertig: Systemstimmen, echte Stimmen und die Beispiele unter **Datei → Beispielprojekte** funktionieren sofort.

## Funktionen

- **Melodiespuren:** Bearbeitung im Klavierrollen-Editor mit 62 Instrumenten in aufklappbaren Kategorien (Tasteninstrumente, Synthesizer, Streicher, Holzbläser, Blechbläser, Schlagwerk, Weltinstrumente und Gesang – von E-Piano und Pfeifenorgel bis Akustikgitarre, Guzheng, Erhu, Sitar und Duduk).
- **Gesang und Songtext:** Das Instrument Gesangsstimme (Vocal) singt englische Silben als Songtext mit integrierten menschlichen Chor-Vokalsamples (ah/eh/ee/oh/oo) und Legato-Phrasierung (35-ms-Überblendungen zwischen Silben); das Instrument Männliche Gesangsstimme (Male Vocal) ist eine formantsynthetisierte Männerstimme, die sich für Rap eignet. Beide akzeptieren englische Silben und japanische Kana (ein Kana pro Note, z. B. き み を お も う); der Songtext erscheint an den Noten im Klavierrollen-Editor.
- **Songtext-Editor:** Songtext-Panel mit Farbverlauf unterhalb des Editors, das während der Wiedergabe die vorherige / aktuelle / nächste Zeile anzeigt; Hintergrundgesang in Klammern wie `(ooh)` oder `(ah)`; kombinierter Gesang, wenn mehrere Noten oder Spuren im selben Takt singen; Übersetzungen pro Takt; eine Songtexttabelle pro Takt mit Silbenzählung, Anhören pro Takt sowie Import / Export von Enhanced LRC.
- **Synchronisierter Songtext (LRC):** `src/farismc/lrc.py` erzeugt Standard-LRC / Enhanced LRC (Zeilen-Zeitstempel, Wort-Zeitstempel, zweisprachige Übersetzungszeilen, `[ti:] [ar:] [length:] [offset:]`-Tags); der Songtext-Editor importiert und exportiert `.lrc` (UTF-8 / GB18030).
- **Drum-Spuren:** Step-Sequenzer-Drummaschine mit Rechtsklick „Takt N kopieren nach…“; Shift+Ziehen oder Shift+Klicken wählt Schläge aus, Delete / Backspace löscht die Auswahl und Esc hebt sie auf.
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
- **Tempo- und Taktart-Map (v0.7):** bis zu 8 Tempoknoten (40–240 BPM, auf jedem Schlag innerhalb eines Takts mit Takt + Schlag und 0,01-Schlag-Genauigkeit) und Taktartwechsel (Voreinstellungen von 4/4 und 3/4 bis 6/8, 7/8, 9/8, 12/8 und 2/2 sowie beliebige benutzerdefinierte Taktarten – siehe v1.3.7 unten); die Umrechnung Schlag → Sekunden erfolgt abschnittsweise integriert, sodass Wiedergabe, Abspielkopf, Loop, WAV-Export und MIDI-Export alle der Map folgen; ältere Projekte ohne Map verhalten sich genau wie mit festem BPM.
- **Struktur-Operationen (v0.7):** Takte auf dem Lineal auswählen, um sie spurenübergreifend zu kopieren / einzufügen / einzusetzen / zu löschen / zu verschieben, und die gesamte Songstruktur verdoppeln / halbieren – alle Schritte sind rückgängig machbar.
- **Markierungsfenster (v0.7):** eine Liste aller Abschnitte zum Anspringen, Umbenennen, Umordnen, Festlegen als Loop oder Löschen; der MIDI-Export enthält Marker-Meta-Events.
- **Kanal-Pegelanzeigen (v0.6):** vertikale Peak- + RMS-Pegelanzeigen an jedem Kanal-, Bus-, Return- und Master-Kanalzug, mit 3 Sekunden gehaltenem Clipping und einem Mix-Reset per Klick (↺).
- **Aufnahme (R):** startet die Wiedergabe und nimmt Noten des virtuellen Klaviers in der aktuellen Melodiespur auf (legt eine Spur „Aufnahme N“ an, wenn eine Drum-Spur ausgewählt ist), optional mit 1/16-Quantisierung.
- **Mehrfachauswahl und Zwischenablage:** Shift+Klick, Shift+Ziehen für die Rahmenauswahl, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, gemeinsames Ziehen und Löschen.
- **Anschlagstärke bearbeiten:** Anschlagstärke-Leiste (ein-/ausblenden), numerische Anschlagstärke und gängige Presets.
- **Spurverwaltung:** Hinzufügen, Duplizieren, nach oben / unten verschieben, Umbenennen, Löschen (bis zu 16 Spuren).
- **MIDI:** Export (SMF Type 1, ein Kanal pro Spur, Drums auf Kanal 10, 480 PPQ) und Import (`.mid` als Spuren oder eine `.mid`-Datei auf das App-Symbol ziehen); Eingabe über externe MIDI-Tastaturen per CoreMIDI mit Hot-Plug-Aktualisierung.
- **Audiospuren und Aufnahme (v0.8):** Audiospur anlegen, Eingabegerät, Kanäle und 44,1 / 48 kHz wählen, während der Wiedergabe mit Eingangsmithören und Pegelanzeige aufnehmen und einen Wellenform-Clip auf der Zeitachse erhalten; macOS fragt beim ersten Einsatz mit Erklärung nach der Mikrofonberechtigung.
- **Audioimport und -bearbeitung (v0.8):** WAV / AIFF / FLAC / MP3 importieren (komprimierte Formate werden mit dem mitgelieferten pedalboard dekodiert); Wellenform-Clips lassen sich verschieben, an beiden Kanten kürzen, teilen, duplizieren, stummschalten, ein-/ausblenden, in dB verstärken, zoomen und einrasten; WSOLA-Zeitdehnung (0,5×–2,0×) und Tonhöhenänderung (±12 Halbtöne) pro Clip funktionieren unabhängig oder folgen dem Projekt-BPM.
- **Audio-Wellenformbearbeitung (v1.2.4):** Audioclips lassen sich im Clip-Kontextmenü oder unter **Clip-Verarbeitung** im Clip-Dialog umkehren, phaseninvertieren (beides umkehrbare Schalter) und auf −1 dB Spitze normalisieren; weiße Fade-Griffe am oberen Rand eines Wellenform-Clips setzen Ein-/Ausblendungen (auf 1/4 Schlag gerastet), und bei aktivem Gain oder Fade wird die Hüllkurve überlagert angezeigt.
- **Minimalistisches Aufnahmefeld (v1.2.4):** Die Schaltfläche **Audio aufnehmen…** in der Werkzeugleiste öffnet ein kompaktes Feld: Zielspur und Bereich wählen, Start / Stopp, eine laufende 12-Sekunden-Wellenform, Eingangspegelanzeige und Aufnahmezeit; unter „Weitere Optionen“ stehen Vorzähler (Aus / 1 Takt / 2 Takte, Standard 1 Takt), automatischer Stopp am Projektende, Eingabegerät / Kanal / Abtastrate, Monitoring, Referenzwiedergabe und optionales **Rauschen nach der Aufnahme bereinigen** (Standard-Voreinstellung Gesang) bereit. Bei Übersteuerung warnt es und nutzt sanfte Begrenzung; Wiedergabe, Referenz und Vorzähler enden vor dem Aufnahmebeginn.
- **Export, Stems und Mastering (v0.8):** WAV-Export als 16 / 24-Bit-PCM oder 32-Bit-Float mit 44,1 / 48 / 96 kHz, ganzes Stück / Loop / Auswahl, mit Analyse von Spitzenpegel, True Peak und LUFS vor dem Export; Stems schreiben eine WAV pro Spur plus die Summe in einen Ordner mit Projektnamen; MP3-Export nutzt ein installiertes ffmpeg / lame; die Mastering-Kette umfasst Master-EQ, Bus-Kompressor, Brickwall-Limiter (Grenze −6 bis −0,1 dBFS) und Loudness-Ziele (−14 / −16 / −23 LUFS), der True Peak liegt immer ≤ 0 dBTP.
- **Audioprojektdateien (v0.8):** `.fmc` verweist per relativem Pfad auf externe Audiodateien und bietet beim Öffnen an, fehlende Dateien zu suchen; automatisches Speichern kopiert kein Audio; **Datei → Dateien sammeln und speichern unter…** packt Projekt und Audio in einen Ordner.
- **MIDI-Performance-Controller (v0.9):** Pitch Bend auf Notenebene (±2 Halbtöne, editierbare Kurvenpunkte), Modulation (CC1), Kanal-CCs und Aftertouch; der Klavierrollen-Editor erhält Bend- und Modulationsspuren zum Zeichnen von Kurven; Pitch Bend / Modulation eines externen MIDI-Keyboards werden bei der Aufnahme mitgeschnitten; alle Controller wirken bei Wiedergabe und Export.
- **Rhythmus- und Quantisierungswerkzeuge (v0.9):** Swing (50–75 % auf Achtel- oder Sechzehntelnoten), Groove-Vorlagen (aus Noten extrahieren oder integriert), Quantisierungsstärke 0–100 % und Humanize (zufällige Abweichungen bei Timing / Anschlag / Länge); anwendbar auf ausgewählte Takte oder die ganze Spur, jederzeit rückgängig zu machen.
- **Arpeggiator (v0.9):** Arpeggiator pro Spur (Up / Down / UpDown / Random / As Played) mit 1/8–1/32-Schritten, Gate und Oktavbereich; gehaltene Akkorde werden automatisch entfaltet und wirken sofort bei Wiedergabe und Export.
- **Akkord- und Tonleiterhilfen (v0.9):** Tonleiter-Sperre (Dur, Moll, Pentatonik, harmonisch Moll, Dorisch, Mixolydisch, Blues) graut Tasten außerhalb der Tonleiter in der Klavierrolle aus; der Akkord-Editor speichert Akkordmarkierungen pro Takt, bietet gängige Akkord-Presets und füllt einen Akkord per Klick ein; MIDI- / Audio-Export muss der Tonleiter nicht folgen.
- **Instrumenten-Inspektor und Sampler (v0.9):** Bei Auswahl einer Melodiespur lassen sich im Inspektor die Synth-Makros (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Tone, Vibrato, Vibrato Rate, Mix – Tone, Vibrato und Vibrato Rate neu in v1.2.4) einstellen, die im Rendern wirken und mit dem Projekt gespeichert werden; das Instrument „Sampler“ lädt WAV- / AIFF-Samples, verteilt sie über einen Tonhöhenbereich und speichert Grundton, Loop-Punkte und einen relativen Pfad (fehlende Samples lassen nur diese Spur stumm).
- **Plugin-Host (v1.0):** macOS Audio Units (systemeigene Instrumente und Effekte) werden in **Plugins → Plugin-Manager…** gescannt, geladen und bearbeitet (aktivieren / deaktivieren, nur aus der FarisMC-Liste deinstallieren, wiederherstellen, neu scannen); VST3-Plugins werden über das mitgelieferte Paket `pedalboard` gescannt und geladen. Instrumenten-Plugins ersetzen im Inspektor den integrierten Synth einer Melodiespur; bis zu zwei Insert-Effekt-Plugins pro Spur über **Plugins → Effekt-Plugin hinzufügen…** / **Effekt-Plugin bearbeiten…** oder die Schaltflächen Hinzufügen… / Parameter… / Entfernen im Inspektor. Der Plugin-Editor zeigt alle Parameter und speichert, lädt und löscht Voreinstellungen pro Plugin. Plugins laufen in einem isolierten Worker-Unterprozess: ohne Plugins arbeitet die App normal, und wenn ein Plugin abstürzt, fehlt oder deaktiviert ist, wird nur dieses Plugin umgangen, während die Statusleiste erklärt, was passiert ist – das Projekt bleibt bearbeitbar und speicherbar.
- **Medienbibliothek (v1.0):** Der Reiter **Bibliothek** im linken Bereich enthält originale Inhalte in vier Kategorien – 9 Drum-Loops, 6 Akkordfolgen, 7 MIDI-Clips und 4 Projektvorlagen. Hören Sie jeden Eintrag an, klicken Sie auf Einfügen (oder doppelklicken Sie), um ihn in die aktuelle Spur zu setzen, oder ziehen Sie ihn auf Piano-Roll, Drum-Raster, Arrangement-Ansicht oder Spurenliste (Ablegen rastet am Raster ein; auf einer unpassenden Spurart wird eine passende neue Spur erstellt). Vorlagen (und eigene `.fmc`-Dateien) starten über **Neu aus Vorlage** oder Doppelklick ein neues Projekt. **Medien importieren** kopiert eigene WAV- / AIFF- / FLAC- / MP3- / MIDI- / `.fmc`-Dateien in die Benutzerbibliothek `~/Library/Application Support/FarisMC/library/` (angezeigt unter **Meine Bibliothek**); die Ordner-Schaltfläche öffnet sie im Finder.
- **MIDI-Clock und virtueller Port (v1.0):** **MIDI → MIDI-Clock-Ausgabe (24 PPQ)** macht FarisMC zum MIDI-Clock-Master und sendet Start / Continue / Stop / Song Position Pointer sowie 24-PPQ-Impulse an alle MIDI-Ausgänge, synchron zu Wiedergabe und Tempowechseln; **MIDI → Virtueller MIDI-Ausgangsport (FarisMC Out)** erstellt eine CoreMIDI-Quelle, mit der sich andere Software verbinden kann. Ein externes MIDI-Keyboard kann mit dem normalen Aufnahmebefehl (R) direkt in die aktuelle Spur aufgenommen werden, ohne das Bildschirmklavier zu benutzen.
- **Ableton Link (v1.0):** **MIDI → Ableton Link aktivieren (Beat-Sync)** tritt über die mitgelieferte `aalink`-Bindung einer Link-Sitzung bei und synchronisiert nur Tempo und Beat-Phase (es werden keine Audiodaten übertragen); das MIDI-Menü zeigt, ob Link verbunden ist, das Tempo und die Anzahl weiterer Teilnehmer.
- **Interoperabilität (v1.0):** **Datei → Mehrspur-MIDI stapelweise exportieren…** schreibt das MIDI des gesamten Projekts plus eine MIDI-Datei pro Spur in einen Ordner; **Datei → MIDI-Dateien stapelweise importieren…** führt mehrere `.mid`-Dateien als Spuren zusammen; **Datei → DAWproject exportieren…** exportiert ein DAWproject-1.0-Paket (`project.xml`, `metadata.xml`, Audio eingebettet unter `audio/`), das DAWproject-kompatible Software öffnen kann.
- **Deklarative Erweiterungspakete (v1.1):** Moderne Erweiterungspakete brauchen kein Python – eine `pack.json` (Format 2) plus WAV-Samples oder einen ONNX-Laufzeitordner genügt. Zwei Engines sind eingebaut: `samples` (WAV-Samples mit Vokal- oder Namenszuordnung, Transposition ab Grundton, Velocity-Skalierung, Loop und Tonumfangsgrenzen) und `onnx-tts` (Kokoro-ONNX-Laufzeit + WORLD-Tonhöhenanpassung, pro Songtext gecacht). Der Assistent **Datei → Erweiterungspaket erstellen…** führt durch Engine, Metadaten und Inhalte und exportiert ein teilbares `.fmcpkg` / `.zip`; **Datei → Erweiterungspaket importieren…** installiert v2-, alte Python- und gemischte Pakete sofort ohne Neustart – deklarative Pakete landen in `~/Library/Application Support/FarisMC/packs/<id>/`, unsichere Einträge und Pfade werden abgelehnt oder übersprungen, und Pakete mit `extensions/*.py` weisen auf ausführbare Skripte hin. Das Format ist in `extensions/README.md` dokumentiert, kopierbare Vorlagen liegen in `packaging/templates/`, und alte Python-Erweiterungen bleiben vollständig kompatibel.
- **Audioanalyse (v1.2):** **Datei → Audioanalyse…** öffnet ein vollständig offline arbeitendes Fenster mit drei Reitern (NumPy + pyworld, nichts wird hochgeladen) für einen Audioclip oder eine WAV- / AIFF- / FLAC- / MP3-Datei; die Berechnung läuft im Hintergrund und Ergebnisse werden rückgängig machbar übernommen: **Audio-Trennung** zerlegt einen Mix in 2 Spuren (Gesang + Begleitung) oder 4 Spuren (Gesang / Schlagzeug / Bass / Sonstiges) und legt sie als ausgerichtete Audiospuren an und/oder exportiert 24-Bit-WAVs; **Automatische Transkription** wandelt eine Melodie in eine Melodiespur um (optional zuerst Gesang trennen, Empfindlichkeit, Quantisierung 1/16–1/4 oder aus, Tonumfang, Zielinstrument und Tonartschätzung) oder Schlagzeug in eine Schlagzeugspur (optional zuerst Schlagzeug trennen → Kick / Snare / Hi-Hat / Sonstiges); **Texterkennung** erkennt gesungene Silben und ordnet deren Vokale zu (a / e / i / o / u), um Songtext einer Gesangsspur oder der ausgewählten Melodiespur zuzuweisen und als Enhanced-LRC-Datei zu exportieren.
- **Rauschunterdrückung bei Aufnahmen (v1.2):** Der Aufnahmedialog enthält den Bereich **Rauschunterdrückung (Aufnahmegerät)**: Beim Stoppen wird die Aufnahme automatisch mit einer Szenenvoreinstellung bereinigt – Aus, Gesang, Sprache, Instrument, Umgebung oder Stark – plus Stärke der Rauschminderung; **Auto-optimieren** misst Grundrauschen, Dynamikbereich und Netzbrummen und stellt die Einstellungen passend ein; **Raumrauschen erfassen** nimmt 1,5 s Raumgeräusch auf; der **Profi-Modus** öffnet Dry/Wet-Mix, adaptives Grundrauschen, FFT-Größe (1024–4096), Stereo-Verknüpfung, Hochpassfilter (0–300 Hz, Ordnung 2–6), 50/60-Hz-Netzbrummenfilter mit Obertonzahl, Noise Gate (Schwelle / Ratio / Attack / Hold / Release / Bereich), De-Click und De-Esser. Die Vergleichsansicht zeigt Roh- und bearbeitete Wellenform übereinander und lässt Roh, Bearbeitet und (im Profi-Modus) das entfernte Rauschen anhören; gespeichert wird die bearbeitete Aufnahme als 24-Bit-WAV, während die Live-Überwachung für geringe Latenz roh bleibt.
- **Natürlicher Gesang für Stimm-Erweiterungen (v1.2):** Die neuronale Stimme und die echte Stimme rendern jetzt ganze Phrasen statt Note für Note: zusammenhängender Gesangtext wird pro Phrase einmal synthetisiert, mit Wortgrenzen aus exakten Token-Zeitstempeln (Kokoro) oder Präfix-DTW (ONNX-Laufzeit), dann per Frame-Salienz auf die Notendauern umverteilt (mehr Zeit für Vokale, Schließlaute und Wortlücken gestaucht), mit ca. 60 ms Gauß-Gleitübergängen, sanftem Einsatz-Abfall, auf langen Tönen ein- und ausblendendem Vibrato, geglätteter Lautstärke zwischen Noten, gezähmter Hochfrequenz-Atemigkeit und natürlichem Ausklang am Phrasenende; eine automatische Registerwahl hält die Stimme im bequemen Bereich, Duett-Timbres mischen einen weichen Chorklang darunter, und `pack.json` kennt nun `speed` / `phrase_speed`. Eine neue Phrasen-API `phrase_render` (`PhraseNote`) erlaubt den Anschluss eigener Gesangsmodelle. Der originale Mehrstimmen-Demo `examples/星光回声_原创多人声.fmc` (neuronale Frauen-/Männerstimme, echte Stimme und Chor, 96 BPM, 16 Takte, mit WAV-Export) liegt unter **Datei → Beispielprojekte** bei.
- **Projekte:** `.fmc` öffnen / speichern, Projekt importieren (Spuren zusammenführen), zuletzt geöffnete Dateien (8), automatisches Speichern und Wiederherstellung nach einem Absturz.
- **Darstellung:** Farbschema Hell / Dunkel / Systemeinstellung folgen; Oberflächentexte, Tooltips, Dialoge, Menüs und Drum-Namen in sechs Sprachen übersetzt (简体中文, English, العربية, Deutsch, Français, Español); Arabisch wechselt auf ein Rechts-nach-links-Layout.
- **Symbole:** Lucide-Liniensymbole (ISC), die zur Laufzeit passend zur Vordergrundfarbe des Themes gerendert werden.
- **Beispielprojekt:** `examples/柠檬风味_原创钢琴曲.fmc` – ein vollständiges 24-Takt-Arrangement mit englischer Strophe der männlichen Gesangsstimme, japanischem Rap-Abschnitt, Hintergrundgesang, chinesischen Übersetzungen pro Takt, einer zweisprachigen `.lrc`-Datei und einem Songtext-/Übersetzungsdokument; daneben liegen mehrere Stimmvarianten; auch der originale Mehrstimmen-Demo `examples/星光回声_原创多人声.fmc` (16 Takte, 96 BPM, neuronale Frauen-/Männerstimme, echte Stimme und Chor, mit WAV) gehört dazu. Im DMG sind sie in die App eingebaut – öffnen Sie sie über **Datei → Beispielprojekte**.
- **Erweiterungen:** Gesangs- und Instrumenten-Erweiterungen liegen in `~/Library/Application Support/FarisMC/extensions/`, außerdem wird der mitgelieferte Ordner `assets/extensions/` der App automatisch geladen (Kopien im Benutzerordner haben Vorrang). Der Ordner `extensions/` im Repository enthält die drei im DMG enthaltenen Erweiterungen: `macos_voice.py` (macOS `say`), `sing_voice.py` (echte Stimme + WORLD-Tonhöhenanpassung) und `neural_voice.py` (neuronale Stimme Kokoro-82M + WORLD). Siehe [`extensions/README.md`](extensions/README.md).
- **Sichtbare Tempo-Ramps:** Wähle in **Arrangieren → Tempo- und Taktart-Map…** die Startposition jedes Tempoknoten über Takt + Schlag innerhalb des Takts (jeder Schlag im Lied, nicht nur Taktgrenzen), dann **Halten**, **Linear verlaufend** oder **Weich ein-/ausblenden**, und sieh dir die BPM-Kurve live über dem Taktgitter an; Wiedergabe, Abspielkopf, Loop sowie WAV- und MIDI-Export folgen der weichen Rampe, und der MIDI-Export schreibt dichte Tempo-Events über Rampen.
- **Schlaggenaue Tempoknoten-Positionen (v1.3.2):** Die **Startposition** der Tempo-Map kombiniert ein Taktfeld und ein Schlagfeld (0,01-Schlag-Genauigkeit, Schritt 0,25 Schlag, begrenzt auf die Taktlänge), sodass Tempowechsel auf jedem Schlag des Lieds statt nur an Taktgrenzen beginnen können; Kurve, Wiedergabe, Loop, WAV-/MIDI-Export und Taktbearbeitungen folgen der gebrochenen Schlagposition.
- **Mehr Exportformate & Fortschrittsdialog (v1.3.3):** **Export Audio** bietet jetzt **WAV, FLAC, AIFF, OGG Vorbis und MP3**; für MP3/OGG sind 128 / 192 / 256 / 320 kbps wählbar, FLAC und AIFF unterstützen 16/24 Bit mit TPDF-Dither. Audio- und Spurenexport öffnen einen modalen **Fortschrittsdialog** mit Live-Prozentanzeige, aktuellem Schritt und **Abbrechen**-Schaltfläche (auch Esc); Abbrechen stoppt das Rendern, räumt temporäre Dateien auf und das Ziel wird weiterhin atomar ersetzt.
- **Aufnahme-Tabs Einfach / Profi & Drehknöpfe (v1.3.4):** **Audio aufnehmen…** trennt die üblichen Einstellungen im Tab **Einfach** von allen feinen Rauschminderungsparametern und dem Residual-Vorhören im Tab **Profi** (**Weitere Optionen** und **Profi-Modus**-Checkbox entfallen); jeder Rauschparameter ist ein Drehknopf mit editierbarem Zahlenfeld (ziehen, Shift für feine Schritte, Mausrad, Strg+Mausrad für größere Schritte, Pfeiltasten, direkt eingeben, Doppelklick zum Zurücksetzen), Preset / Schalter / Reduktion bleiben zwischen den Tabs synchron, und die Tonhöhenabweichung des Makros **Natural** ist auf ±3 Cent begrenzt, damit Klavier und Gitarre natürlich klingen.
- **Automation weich ein-/ausblenden:** Die **Interpolationsart** im **Automatisierung**-Editor bietet **Weich ein-/ausblenden** und zeichnet glatte S-Kurven zwischen Steuerpunkten; Wiedergabe und Export nutzen dieselben Smoothstep-Werte.
- **Plugin-Latenzausgleich & Dither:** Die Plugin-Latenz wird automatisch gemessen (AU-Meldung, VST3-Impulsantwort) und in Insert-Ketten sowie bei Instrument-Plugins ausgeglichen; der WAV-Export mit 16/24 Bit fügt standardmäßig deterministisches TPDF-Dither hinzu (im Exportdialog abwählbar, für 32-Bit-Float und MP3 deaktiviert).
- **Faltungshall & weicherer Sampler:** Der eingebaute Hall ist eine zweibandige Stereo-Faltungsimpulsantwort mit vereinzelten frühen Reflexionen; der Sampler tastet mit kubischer Catmull-Rom-Interpolation ab und transponiert sauberer.
- **Mastering-Referenzabgleich:** Lade in **Datei → Mastering…** unter **Referenzabgleich** eine Referenzdatei (WAV / AIFF / FLAC / MP3), vergleiche nach der Hintergrundanalyse die Spektren von Mix und Referenz im Diagramm und übernimm die vorgeschlagenen EQ-Gains (Tiefen / Mitten / Höhen) samt Loudness-Ziel per Klick.
- **Take-Comping und mehrere Takes:** Rechtsklick auf einen Audioclip → **Neuen Take aufnehmen (ab Clip-Anfang)…** zum Aufnehmen während der Wiedergabe, dann **Take-Comping / Verwalten…** öffnen und auf jeder Take-Zeile ziehen, um zu wählen, welche Aufnahme in welchem Bereich spielt (Raster 1/16, 1/8, 1/4 Schlag, ein Takt oder aus); Rechtsklick auf einen Comp-Abschnitt stellt das Original wieder her, und in der Arrangieransicht werden Take-Wellenformen und genutzte Bereiche goldfarben überlagert. Takes und Comp-Bereiche bleiben beim Teilen, Kürzen, Kopieren und Löschen von Takten ausgerichtet und werden mit dem Projekt gespeichert (fehlende Take-Dateien lassen sich neu zuordnen, „Dateien sammeln“ packt sie mit ein); Abbrechen verwirft den neuen Take.
- **Bezier-Automation:** Die **Interpolation** im **Automatisierung**-Editor bietet **Bezier** mit zwei ziehbaren Steuerpunkten pro Abschnitt; Wiedergabe und Export nutzen dieselbe kubische Kurve, und die Steuerpunkte bleiben beim Hinzufügen, Verschieben oder Löschen von Punkten erhalten.
- **Monitoring mit geringer Latenz:** Aktiviere in **Audio aufnehmen…** die **Eingangsüberwachung** und wähle den **Monitoring-Puffer**: **Geringe Latenz (16 ms)** (Standard), **Standard (32 ms)** oder **Stabil (64 ms)**; der Eingang läuft in 128-Frame-Blöcken durch einen begrenzten Jitter-Puffer mit knacksfreiem 64-Frame-Einblenden, und bei abweichender Geräte-Abtastrate wird das Monitoring in Echtzeit weich umgerechnet.
- **Export mit Überabtastung:** Der Exportdialog ergänzt **Überabtastung** (Aus / 2× / 4×) für WAV-, Stem-Export und Analyse vor dem Export — der Mix wird für True-Peak-Begrenzung hochabgetastet und mit einem anti-aliasenden FFT-Resampler zurückgerechnet, für sauberere Höhen; für MP3 deaktiviert.
- **Natürliche Variation pro Note (v1.3.1):** Die Gruppe **Instrument Parameters** im Inspector erhält den Regler **Natural** (0–100 %, Standard 0 % = aus) – eine deterministische Variation pro Note bei Tonhöhe (höchstens ±3 Cent seit v1.3.4), Pegel (±1–3 dB), Helligkeit, Ausklangdauer und etwas Anschlagsrauschen, sodass wiederholte Noten bei Guzheng, Pipa, Klavier, Gitarre und anderen Instrumenten nicht mehr identisch klingen; wird pro Spur im Projekt gespeichert.
- **Takte vor oder nach jedem Takt hinzufügen (v1.3.5–v1.3.6):** Die Werkzeugleiste der Arrangement-Ansicht hat eine hervorgehobene Schaltfläche **＋ Takt hinzufügen**, die immer einen Dialog öffnet — Bezugstakt wählen, **Vor diesem Takt** oder **Nach diesem Takt** und die Anzahl festlegen (auch Anhängen am Ende). Alle Melodie-, Schlagzeug- und Audiospuren verschieben sich gemeinsam, eingefügte Takte starten leer, die Taktauswahl wird gelöscht, und das Einfügen ist widerrufbar. Klicken Sie im Lineal erneut auf einen ausgewählten Takt (oder drücken Sie Esc), um die Taktbereichsauswahl aufzuheben. Die maximale Liedlänge beträgt 256 Takte (Standard 8). Drum-Grid-Namen und #1–#24 passen sich jeder Sprache an, und aktive Mute- (M, satt rot) / Solo-Tasten (S, satt gold) sind im hellen und dunklen Thema klar sichtbar.
- **Takte & Abschnitte löschen (v1.3.5):** Taktbereich auswählen und Delete / Backspace drücken (oder Rechtsklick ins Lineal → Delete selected bars); Esc oder ein erneuter Klick auf einen ausgewählten Takt löscht die Auswahl. Abschnittsmarkierungen über Delete section im Bearbeiten-Dialog, das Rechtsklick-Menü des Lineals oder das Markers-Fenster löschen; Abschnitte, Akkorde, Tempo-/Taktart-Knoten und der Loop wandern mit eingefügten oder gelöschten Takten mit. Die Hauptwerkzeugleiste enthält außerdem projektweite Rückgängig-/Wiederholen-Schaltflächen.
- **Deutlichere Drum-Grid-Auswahl mit Umschalt (v1.3.6):** Mit Umschalt+Klick oder Umschalt+Ziehen ausgewählte Hits zeigen eine gefüllte Akzentmarkierung mit Haken (Blau im hellen, Hellblauviolett im dunklen Thema) und ein kräftigeres gestricheltes Auswahlrechteck.

- **Freie Taktarten (v1.3.7):** Die Taktart-Auswahl in der Werkzeugleiste und die Tempo- und Taktart-Map bieten jetzt neben 4/4, 3/4, 2/4, 5/4 und 6/4 auch **6/8, 7/8, 9/8, 12/8 und 2/2** sowie **Benutzerdefiniert…** mit beliebigem Zähler von 1 bis 32 und Nenner 1, 2, 4, 8 oder 16. Die Taktlänge wird nach dem Nenner berechnet; Raster, Lineal, Metronom-Akzente, Aufnahme-Einzähler, Positionsanzeige, Automationsspuren, MIDI-Import und -Export sowie Strukturbefehle folgen der aktiven Taktart. Zusammengesetzte Taktarten wie 6/8, 9/8 und 12/8 betonen jeden dritten Achtelschlag, und im Taktart-Feld des Dialogs lässt sich eine Taktart auch direkt eintippen.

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
- **Erweiterungen:** Das DMG enthält bereits `macos_voice.py` und `sing_voice.py`, daher sind die Systemstimmen und echten Stimmen sofort nach der Installation ohne weitere Schritte nutzbar; `neural_voice.py` ist ebenfalls enthalten und funktioniert, sobald die schlanke Laufzeit per Klick über **Datei → Neuronale Stimmen-Laufzeit herunterladen…** installiert ist (ca. 121 MB; dieselbe Zip lässt sich auch manuell über Datei → Erweiterungspaket importieren… einspielen); in einem Quellcode-Checkout mit `kokoro` (PyTorch) wird stattdessen das In-Process-Modell verwendet. Um selbst Erweiterungen hinzuzufügen oder zu ersetzen, `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"` ausführen, Dateien aus `extensions/` dorthin kopieren und FarisMC neu starten (Benutzerkopien haben Vorrang vor integrierten; mit `FARISMC_EXTENSIONS_DIR` wird nur dieses Verzeichnis gescannt). Erweiterungsinstrumente erscheinen am Ende der Instrumentenlisten. Eine fehlgeschlagene Erweiterung wird protokolliert und bringt die App nie zum Absturz; Spuren, die ein Erweiterungsinstrument verwenden, fallen auf E-Piano zurück, Außerdem lassen sich Stimmpakete (`.zip`) direkt über **Datei → Erweiterungspaket importieren…** importieren (werden in den Benutzer-Erweiterungsordner installiert und sofort ohne Neustart neu geladen; gleichnamige Erweiterungen ersetzen die integrierten Kopien); `uv run python packaging/build_voice_pack.py` erzeugt teilbare Pakete für die drei Erweiterungen (`dist/FarisMC-voice-pack-neural-<Version>.zip` und `dist/FarisMC-voice-pack-bundle-<Version>.zip`), und `uv run python packaging/build_neural_runtime.py` baut `dist/FarisMC-voice-pack-neural-runtime.zip` – das eigenständige Laufzeitpaket mit portablem Python 3.12 + ONNX-Kokoro-Modell (ca. 121 MB), das nach `~/Library/Application Support/FarisMC/runtimes/neural/` installiert wird. wenn die Erweiterung entfernt wurde. Siehe [`extensions/README.md`](extensions/README.md).

## Projektstruktur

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
extensions/               Mitgelieferte Sprach-Erweiterungen (im DMG enthalten)
examples/                 Example projects, lyrics and audio exports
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
- **aalink** ([aalink](https://pypi.org/project/aalink/), GPL-3.0-or-later) – Python-Bindung für Ableton Link zur Tempo- und Beat-Synchronisierung.
- **pedalboard** ([pedalboard](https://pypi.org/project/pedalboard/), GPL-3.0) – VST3-Plugin-Hosting für den Plugin-Worker.
