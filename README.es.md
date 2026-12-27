# FarisMC

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | **Español**

<img src="src/farismc/assets/icon.png" width="120" alt="FarisMC icon">

FarisMC es una aplicación de escritorio local para crear música en macOS, creada con Python, PySide6 y NumPy. Se ejecuta de forma nativa en Macs con Apple Silicon e incluye una interfaz completa en seis idiomas: 简体中文, English, العربية (de derecha a izquierda), Deutsch, Français y Español. En el primer inicio eliges el idioma de la interfaz (el idioma de macOS aparece preseleccionado); puedes cambiarlo en cualquier momento desde **Visualización → Idioma**, y la aplicación recuerda tu elección.

## Documentación

- **Manual en línea** (inglés por defecto, cambia el idioma en la barra superior): <https://kboushi.github.io/farismc/>
  - [简体中文](https://kboushi.github.io/farismc/zh/) · [العربية](https://kboushi.github.io/farismc/ar/) · [Deutsch](https://kboushi.github.io/farismc/de/) · [Français](https://kboushi.github.io/farismc/fr/) · [Español](https://kboushi.github.io/farismc/es/)
- **Descargas:** <https://github.com/Kboushi/farismc/releases>

## Descarga e instalación

Descarga la última versión: [Versiones de FarisMC](https://github.com/Kboushi/farismc/releases/latest).

1. Abre `FarisMC-<version>-arm64.dmg`. La ventana de instalación está en inglés: arrastra **FarisMC** a la carpeta **Applications** y, a continuación, expulsa la imagen de disco.
2. Inicia FarisMC desde Launchpad o Applications.
3. En el primer inicio, elige el idioma de la interfaz en la lista (el idioma de macOS aparece preseleccionado). Puedes cambiarlo más adelante en **Visualización → Idioma**.

Si macOS muestra un aviso como **«Apple couldn't verify 'FarisMC' is free of malware…»** (Apple no pudo verificar que FarisMC esté libre de malware…), haz clic en **Done** (no hagas clic en **Move to Trash**). Esto ocurre porque la aplicación está firmada de forma ad hoc y no está notarizada por Apple, no porque se haya detectado malware. Con FarisMC en Applications, ejecuta el siguiente comando en Terminal para eliminar la marca de cuarentena y vuelve a abrir la aplicación:

```bash
xattr -dr com.apple.quarantine /Applications/FarisMC.app
```

Requiere un Mac con Apple Silicon (M1/M2/M3/M4, arm64) y macOS 13 o posterior.

## Ejecutar desde el código fuente

```bash
uv sync
uv run farismc                                # open an empty project
uv run farismc path/to/project.fmc            # open a project on startup
uv run farismc path/to/song.mid               # open a MIDI file (same as File → Import MIDI…)
FARISMC_LANGUAGE=de uv run farismc            # temporary UI language: zh / en / ar / de / fr / es
```

`uv` utiliza automáticamente Python 3.15, tal como se especifica en `.python-version`.

## Crear el DMG

```bash
zsh packaging/build_dmg.sh
```

El script usa PyInstaller para crear un `dist/FarisMC.app` independiente (incluye Python, PySide6, NumPy, PortAudio, las muestras de coro y pyworld) y después usa `hdiutil` para crear `dist/FarisMC-<version>-<arch>.dmg` con una ventana de instalación de arrastrar a Applications. Entrega el DMG a otras personas: arrástralo a Applications y listo.

## Funciones

- **Pistas melódicas:** edición en piano roll con 34 instrumentos (Electric Piano, Synth Lead, Bass, Warm Pad, Pluck, Bell, Organ, Distortion Lead, Vocal, Male Vocal, Violin, Cello, Strings, Harp, Flute, Clarinet, Saxophone, Trumpet, French Horn, Tuba, Acoustic Piano, Harpsichord, Marimba, Xylophone, Glockenspiel, Tubular Bells y más).
- **Voces y letras:** el instrumento Vocal canta letras de sílabas en inglés con muestras vocales de coro humano integradas (ah/eh/ee/oh/oo) y fraseo legato (fundidos de 35 ms entre sílabas); el instrumento Male Vocal es una voz masculina sintetizada por formantes, adecuada para rap. Ambos aceptan sílabas en inglés y kana japonés (un kana por nota, p. ej. き み を お も う); las letras aparecen sobre las notas en el piano roll.
- **Editor de letras:** panel de letras con degradado bajo el editor que muestra la línea anterior / actual / siguiente durante la reproducción; coros en paréntesis como `(ooh)` o `(ah)`; voces compuestas cuando varias notas o pistas cantan en el mismo compás; traducciones por compás; una tabla de letras por compás con recuento de sílabas, audición por compás e importación / exportación de Enhanced LRC.
- **Letras sincronizadas (LRC):** `src/farismc/lrc.py` genera LRC estándar / Enhanced LRC (marcas de tiempo de línea, marcas de tiempo de palabra, líneas de traducción bilingües, etiquetas `[ti:] [ar:] [length:] [offset:]`); el editor de letras importa y exporta `.lrc` (UTF-8 / GB18030).
- **Pistas de batería:** caja de ritmos con secuenciador por pasos y la opción «Copiar compás N a…» del menú contextual.
- **Efectos por pista:** Ninguno / Delay / Reverb, además de volumen, pan, silencio y solo.
- **Mezclador (v0.5):** una tira de canal por pista (conmutadores EQ / COMP, M / S, pan, fader vertical con lectura en dB, selector de efecto) y una tira maestra con limitador.
- **EQ de tres bandas:** estante grave (40–500 Hz), campana media (200–8000 Hz, Q 0.3–4.0), estante agudo (2–12 kHz), ±18 dB, conmutables de forma independiente.
- **Compresor:** umbral −48–0 dB, relación 1–20:1, ataque 1–200 ms, liberación 20–1000 ms, ganancia de compensación 0–24 dB, rodilla suave de 6 dB.
- **Limitador maestro:** activado por defecto; limita suavemente los picos por encima de −1.9 dBFS para que la salida permanezca por debajo de 0 dBFS.
- **Buses y retornos (v0.6):** hasta 8 pistas de bus con su propio volumen, pan, EQ, compresor y efecto; dos pistas de retorno (Reverb / Delay) alimentadas por envíos por pista (Pre / Post, −∞–0 dB); mezcla de efecto por pista.
- **Compresión sidechain (v0.6):** elige una pista de origen de sidechain y un filtro paso alto de sidechain (desactivado o 80–300 Hz); el origen solo controla la detección y nunca entra en la salida.
- **Ajustes predefinidos de mezcla (v0.6):** cinco ajustes de EQ y cinco de compresor (Flat / Vocal / Drums / Bass / Piano).
- **Curvas de automatización (v0.6):** automatiza volumen, pan, ganancias de EQ, umbral del compresor, mezcla de efecto y volumen maestro a lo largo del tiempo con interpolación lineal o de retención y ajuste a la cuadrícula; el WAV exportado sigue la automatización.
- **Vista de arreglo:** línea de tiempo de toda la canción (pistas × compases) para clips, marcadores de sección (estrofa / estribillo / puente / interludio / outro / personalizado), mapa de tempo multipunto (40–240 BPM, hasta 8 nodos) y mapa de compases, operaciones de estructura (copiar / pegar / insertar / eliminar / mover compases, duplicar / reducir a la mitad) y exportación MIDI con marcadores.
- **Medidores de canal (v0.6):** medidores verticales de pico + RMS en cada tira de canal, bus, retorno y maestro, con retención de clip de 3 segundos y reinicio de la mezcla con un clic (↺).
- **Grabación (R):** reproduce y graba notas del teclado virtual en la pista melódica actual (crea una pista «Recording N» cuando se selecciona una pista de batería), con cuantización opcional de 1/16.
- **Selección múltiple y portapapeles:** Mayús+clic, marco con Mayús+arrastrar, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, arrastre y eliminación en lote.
- **Edición de velocidad:** carril de velocidad (mostrar / ocultar), velocidad numérica y valores predefinidos comunes.
- **Gestión de pistas:** añadir, duplicar, subir / bajar, renombrar, eliminar (hasta 16 pistas).
- **MIDI:** exportación (SMF Type 1, un canal por pista, batería en el canal 10, 480 PPQ) e importación (`.mid` como pistas, o arrastra un `.mid` sobre el icono de la aplicación); entrada de teclado MIDI externo mediante CoreMIDI con actualización al conectar en caliente.
- **Proyectos:** abrir / guardar `.fmc`, importar proyecto (combinar pistas), archivos recientes (8), autoguardado y recuperación tras bloqueo, exportación WAV (44.1 kHz · 16 bits · estéreo).
- **Apariencia:** tema claro / oscuro / seguir el sistema; textos de la interfaz, descripciones emergentes, diálogos, menús y nombres de batería traducidos a seis idiomas (简体中文, English, العربية, Deutsch, Français, Español); el árabe cambia a diseño de derecha a izquierda.
- **Iconos:** iconos de línea Lucide (ISC) renderizados en tiempo de ejecución para adaptarse al color de primer plano del tema.
- **Proyecto de ejemplo:** `examples/柠檬风味_原创钢琴曲.fmc` — un arreglo completo de 24 compases con estrofa de voz masculina en inglés, sección de rap en japonés, coros, traducciones al chino por compás, un archivo `.lrc` bilingüe y un documento de letras / traducción; varias variantes de voz acompañan al proyecto.
- **Extensiones:** las extensiones de voz / instrumento se encuentran en `~/Library/Application Support/FarisMC/extensions/` y se cargan al iniciar. La carpeta `extensions/` del repositorio contiene tres ejemplos: `macos_voice.py` (macOS `say`), `sing_voice.py` (voz real + afinación de tono WORLD) y `neural_voice.py` (voz neuronal Kokoro-82M + WORLD). Consulta [`extensions/README.md`](extensions/README.md).

## Atajos de teclado

| Atajo | Acción |
| --- | --- |
| Space | Reproducir / Pausar |
| R | Iniciar / detener la grabación |
| Return | Ir al inicio |
| ⌘N / ⌘O / ⌘S / ⇧⌘S | Nuevo / Abrir / Guardar / Guardar como |
| ⌘E | Exportar WAV |
| ⇧⌘I | Importar proyecto (combinar pistas) |
| ⌘Z / ⇧⌘Z | Deshacer / Rehacer |
| Delete / Backspace | Eliminar notas / golpes de batería seleccionados |
| ⌘A / ⌘C / ⌘V / ⌘X / ⌘D | Seleccionar todo / Copiar / Pegar / Cortar / Duplicar |
| L / M | Bucle / Metrónomo |
| ⌘= / ⌘− | Acercar / alejar la línea de tiempo |
| A W S E D F T G Y H U J K | Piano virtual (de C a C agudo) |
| Z / X | Bajar / subir una octava en el piano virtual |
| Esc | Cancelar el arrastre / la selección actual |

## Proyectos, MIDI y extensiones

- **Importar proyecto:** Archivo → Importar proyecto (combinar pistas)… (⇧⌘I) combina otro proyecto `.fmc` en el actual; si el proyecto actual está vacío, lo adopta por completo.
- **Exportación MIDI:** Archivo → Exportar MIDI… escribe SMF Type 1, 480 PPQ, con tempo, compás, nombres de pista y programas GM; un canal por pista y batería en el canal GM 10.
- **Importación MIDI:** Archivo → Importar MIDI… (o elige un `.mid` en el diálogo Abrir, o pasa una ruta `.mid` en la línea de comandos). Las notas melódicas se asignan a instrumentos integrados según el programa GM, el canal de batería se asigna a 24 carriles de batería, y las notas fuera de rango o desconocidas se omiten con un recuento. Si el proyecto está vacío, adopta el archivo; si no, las pistas se añaden al final (se puede deshacer).
- **Teclado MIDI externo:** CoreMIDI de macOS sin necesidad de controladores. Actívalo en **MIDI Input → Enable External MIDI Input**; el estado del interruptor se recuerda.
- **Extensiones:** ejecuta `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"` y copia allí `extensions/macos_voice.py`, `extensions/sing_voice.py` y `extensions/neural_voice.py`; después reinicia FarisMC. Los instrumentos de extensión aparecen al final de las listas de instrumentos. `sing_voice.py` necesita macOS `say` y `pyworld`; `neural_voice.py` también necesita `kokoro` (PyTorch) — el DMG omite las voces neuronales y recurre a las voces integradas; ejecútalo desde el código fuente con `uv run farismc` para usarlas. Una extensión con errores se registra en el informe y nunca rompe la aplicación; las pistas que usan un instrumento de extensión recurren a Electric Piano si se elimina la extensión. Consulta [`extensions/README.md`](extensions/README.md).

## Estructura del proyecto

```text
src/farismc/__init__.py   Entry point (first-run language choice, startup)
src/farismc/i18n.py       UI translations for six languages
src/farismc/ui/           Main window, editors, mixer, arrangement, dialogs
src/farismc/assets/       Icons, choir samples and Lucide icon set
packaging/                DMG build scripts and installation notes
extensions/               Example voice extensions (not bundled in the app)
examples/                 Example project, lyrics and audio exports
docs/                     Online manual source (GitHub Pages)
```

## Licencias

- **FarisMC** — Apache License 2.0.
- **Iconos Lucide** (v0.544.0, ISC) — archivos SVG en `src/farismc/assets/icons/`, consulta [`src/farismc/assets/icons/LICENSE.txt`](src/farismc/assets/icons/LICENSE.txt).
- **Muestras de coro** (CC BY 4.0) — `src/farismc/assets/choir/` contiene muestras vocales de coro humano de AgentSound **vocalset-choir**, derivadas del conjunto de datos VocalSet:

  > Choir samples derived from VocalSet (Wilkins, Seetharaman, Wahl, Pardo 2018), CC BY 4.0, https://doi.org/10.5281/zenodo.1442513

  CC BY 4.0 permite el uso comercial, pero la atribución anterior debe mantenerse en las versiones públicas (incluida la música exportada con este software). FarisMC recortó, mezcló en mono y alineó en sonoridad las muestras; consulta [`src/farismc/assets/choir/ATTRIBUTION.txt`](src/farismc/assets/choir/ATTRIBUTION.txt).
- **Vocoder WORLD** (mediante [pyworld](https://github.com/JeremyCCHsu/Python-Wrapper-for-World-Vocoder), MIT; WORLD en sí es BSD modificado por el HTS Working Group) — afinación de tono para las extensiones de voz real y voz neuronal.
- **Kokoro-82M** ([hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), Apache-2.0) — modelo de habla para la extensión de voz neuronal; los pesos se descargan en el primer uso.
- **Voces `say` de macOS** — la extensión de voz real llama al sintetizador de voz del sistema (no se incluyen datos de voz); el audio exportado está sujeto a los términos de licencia de Apple para las voces del sistema.
