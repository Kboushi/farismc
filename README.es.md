# FarisMC

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | **Español**

<img src="https://kboushi.github.io/farismc/images/icon.png" width="120" alt="FarisMC icon">

FarisMC es una aplicación de escritorio local para crear música en macOS, creada con Python, PySide6 y NumPy. Se ejecuta de forma nativa en Macs con Apple Silicon e incluye una interfaz completa en seis idiomas: 简体中文, English, العربية (de derecha a izquierda), Deutsch, Français y Español. En el primer inicio eliges el idioma de la interfaz (el idioma de macOS aparece preseleccionado); puedes cambiarlo en cualquier momento desde **Visualización → Idioma**, y la aplicación recuerda tu elección.

## Capturas de pantalla

![Ventana principal de FarisMC: pistas, piano roll, letra, carril de velocidad e inspector de instrumento](https://kboushi.github.io/farismc/images/main-window.png)

![Vista de arreglo: clips, secciones y marcadores en una canción de 24 compases](https://kboushi.github.io/farismc/images/arrangement-view.png)

![Mezclador: canales, bus, retornos de reverb y delay, limitador maestro y medidores](https://kboushi.github.io/farismc/images/mixer-view.png)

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

El script usa PyInstaller para crear un `dist/FarisMC.app` independiente (incluye Python, PySide6, NumPy, PortAudio, las muestras de coro, pyworld, las tres extensiones de voz, el enlace de Ableton Link (`aalink`), el enlace de host VST3 (`pedalboard`), el worker de plugins y los proyectos de ejemplo) y después usa `hdiutil` para crear `dist/FarisMC-<version>-<arch>.dmg` con una ventana de instalación de arrastrar a Applications. Entrega el DMG a otras personas: arrástralo a Applications y listo; las voces del sistema, las voces reales y los ejemplos de **Archivo → Proyectos de ejemplo** funcionan de inmediato.

## Funciones

- **Pistas melódicas:** edición en piano roll con 62 instrumentos organizados en categorías plegables (Teclados, Sintetizadores, Cuerdas, Maderas, Metales, Percusión, Instrumentos del mundo y Voz: desde piano eléctrico y órgano de tubos hasta guitarra acústica, guzheng, erhu, sitar y duduk).
- **Voces y letras:** el instrumento Vocal canta letras de sílabas en inglés con muestras vocales de coro humano integradas (ah/eh/ee/oh/oo) y fraseo legato (fundidos de 35 ms entre sílabas); el instrumento Male Vocal es una voz masculina sintetizada por formantes, adecuada para rap. Ambos aceptan sílabas en inglés y kana japonés (un kana por nota, p. ej. き み を お も う); las letras aparecen sobre las notas en el piano roll.
- **Editor de letras:** panel de letras con degradado bajo el editor que muestra la línea anterior / actual / siguiente durante la reproducción; coros en paréntesis como `(ooh)` o `(ah)`; voces compuestas cuando varias notas o pistas cantan en el mismo compás; traducciones por compás; una tabla de letras por compás con recuento de sílabas, audición por compás e importación / exportación de Enhanced LRC.
- **Letras sincronizadas (LRC):** `src/farismc/lrc.py` genera LRC estándar / Enhanced LRC (marcas de tiempo de línea, marcas de tiempo de palabra, líneas de traducción bilingües, etiquetas `[ti:] [ar:] [length:] [offset:]`); el editor de letras importa y exporta `.lrc` (UTF-8 / GB18030).
- **Pistas de batería:** caja de ritmos con secuenciador por pasos y la opción «Copiar compás N a…» del menú contextual; Shift+arrastrar o Shift+clic selecciona golpes, Delete / Backspace elimina la selección y Esc la borra.
- **Efectos por pista:** Ninguno / Delay / Reverb, además de volumen, pan, silencio y solo.
- **Mezclador (v0.5):** una tira de canal por pista (conmutadores EQ / COMP, M / S, pan, fader vertical con lectura en dB, selector de efecto) y una tira maestra con limitador.
- **EQ de tres bandas:** estante grave (40–500 Hz), campana media (200–8000 Hz, Q 0.3–4.0), estante agudo (2–12 kHz), ±18 dB, conmutables de forma independiente.
- **Compresor:** umbral −48–0 dB, relación 1–20:1, ataque 1–200 ms, liberación 20–1000 ms, ganancia de compensación 0–24 dB, rodilla suave de 6 dB.
- **Limitador maestro:** activado por defecto; limita suavemente los picos por encima de −1.9 dBFS para que la salida permanezca por debajo de 0 dBFS.
- **Buses y retornos (v0.6):** hasta 8 pistas de bus con su propio volumen, pan, EQ, compresor y efecto; dos pistas de retorno (Reverb / Delay) alimentadas por envíos por pista (Pre / Post, −∞–0 dB); mezcla de efecto por pista.
- **Compresión sidechain (v0.6):** elige una pista de origen de sidechain y un filtro paso alto de sidechain (desactivado o 80–300 Hz); el origen solo controla la detección y nunca entra en la salida.
- **Ajustes predefinidos de mezcla (v0.6):** cinco ajustes de EQ y cinco de compresor (Flat / Vocal / Drums / Bass / Piano).
- **Curvas de automatización (v0.6):** automatiza volumen, pan, ganancias de EQ, umbral del compresor, mezcla de efecto y volumen maestro a lo largo del tiempo con interpolación lineal o de retención y ajuste a la cuadrícula; el WAV exportado sigue la automatización.
- **Vista de arreglo:** línea de tiempo de toda la canción (pistas × compases) para clips, marcadores de sección (estrofa / estribillo / puente / interludio / outro / personalizado), mapa de tempo multipunto (40–240 BPM, hasta 8 nodos, colocables en cualquier tiempo dentro de un compás) y mapa de compases, operaciones de estructura (copiar / pegar / insertar / eliminar / mover compases, duplicar / reducir a la mitad) y exportación MIDI con marcadores.
- **Medidores de canal (v0.6):** medidores verticales de pico + RMS en cada tira de canal, bus, retorno y maestro, con retención de clip de 3 segundos y reinicio de la mezcla con un clic (↺).
- **Grabación (R):** reproduce y graba notas del teclado virtual en la pista melódica actual (crea una pista «Recording N» cuando se selecciona una pista de batería), con cuantización opcional de 1/16.
- **Selección múltiple y portapapeles:** Mayús+clic, marco con Mayús+arrastrar, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, arrastre y eliminación en lote.
- **Edición de velocidad:** carril de velocidad (mostrar / ocultar), velocidad numérica y valores predefinidos comunes.
- **Gestión de pistas:** añadir, duplicar, subir / bajar, renombrar, eliminar (hasta 16 pistas).
- **MIDI:** exportación (SMF Type 1, un canal por pista, batería en el canal 10, 480 PPQ) e importación (`.mid` como pistas, o arrastra un `.mid` sobre el icono de la aplicación); entrada de teclado MIDI externo mediante CoreMIDI con actualización al conectar en caliente.
- **Pistas de audio y grabación (v0.8):** crea una pista de audio, elige dispositivo de entrada, canales y frecuencia 44,1 / 48 kHz, graba durante la reproducción con monitorización de entrada y medidor de nivel, y obtén un clip con forma de onda en la línea de tiempo; macOS pide permiso de micrófono la primera vez con una explicación.
- **Importación y edición de audio (v0.8):** importa WAV / AIFF / FLAC / MP3 (los formatos comprimidos se decodifican con pedalboard incluido); los clips con forma de onda se pueden mover, recortar por ambos bordes, dividir, duplicar, silenciar, aplicar fundidos, ganancia en dB, zoom e imán; el estiramiento temporal WSOLA (0,5×–2,0×) y la transposición (±12 semitonos) por clip funcionan por separado o siguiendo el BPM del proyecto.
- **Edición de la forma de onda de audio (v1.2.4):** los clips de audio se pueden invertir, invertir su fase (ambos interruptores reversibles) y normalizar a un pico de −1 dB desde el menú contextual del clip o **Procesamiento del clip** en su diálogo; arrastra los tiradores blancos de fundido del borde superior para ajustar la entrada / salida (con imán de 1/4 de tiempo), mostrando la envolvente de ganancia / fundido superpuesta cuando está activa.
- **Panel de grabación minimalista (v1.2.4):** el botón **Grabar audio…** de la barra de herramientas abre un panel compacto: pista y rango de destino, Iniciar / Detener, forma de onda en directo de 12 segundos, medidor de entrada y reloj; en «Más opciones»: cuenta atrás (Desactivada / 1 compás / 2 compases, 1 compás por defecto), detener automáticamente al final del proyecto, dispositivo / canal / frecuencia de muestreo, monitorización, reproducción de referencia y **Limpiar el ruido tras grabar** opcional (preajuste Voz por defecto). Avisa de saturación y aplica limitación suave; reproducción, referencia y cuenta atrás terminan antes de grabar.
- **Exportación, stems y mastering (v0.8):** exporta WAV en PCM de 16 / 24 bits o float de 32 bits a 44,1 / 48 / 96 kHz, canción completa / bucle / selección, con análisis de pico, true peak y LUFS antes de exportar; los stems escriben un WAV por pista más la mezcla master en una carpeta con el nombre del proyecto; la exportación MP3 usa ffmpeg / lame si está instalado; la cadena de mastering añade EQ master, compresor de bus, limitador brickwall (techo −6 a −0,1 dBFS) y objetivos de sonoridad (−14 / −16 / −23 LUFS), con true peak siempre ≤ 0 dBTP.
- **Archivos de proyecto de audio (v0.8):** `.fmc` referencia archivos de audio externos con rutas relativas y ofrece reubicar los que falten al abrir; el autoguardado no copia audio; **Archivo → Recopilar archivos y guardar como…** empaqueta el proyecto y su audio en una carpeta.
- **Controladores de expresión MIDI (v0.9):** pitch bend a nivel de nota (±2 semitonos, puntos de curva editables), modulación (CC1), CC de canal y aftertouch; el piano roll añade carriles de controlador de bend y modulación para dibujar curvas; el pitch bend / la modulación de un teclado MIDI externo se graban en la toma; todos los controladores se aplican en la reproducción y la exportación.
- **Herramientas de ritmo y cuantización (v0.9):** Swing (50–75 % en corcheas o semicorcheas), plantillas de groove (extraídas de notas o integradas), fuerza de cuantización 0–100 % y humanización (desfases aleatorios de tiempo / velocidad / duración); se aplican a los compases seleccionados o a toda la pista y siempre se pueden deshacer.
- **Arpegiador (v0.9):** arpegiador por pista (Up / Down / UpDown / Random / As Played) con pasos de 1/8 a 1/32, gate y rango de octavas; los acordes sostenidos se despliegan automáticamente y surten efecto de inmediato en la reproducción y la exportación.
- **Ayudas de acordes y escalas (v0.9):** el bloqueo de escala (mayor, menor, pentatónica, menor armónica, dórica, mixolidia, blues) atenúa las teclas fuera de escala en el piano roll; el editor de acordes guarda un marcador por compás, ofrece ajustes predefinidos y coloca un acorde con un clic; la exportación MIDI / de audio no se obliga a seguir la escala.
- **Inspector de instrumento y sampler (v0.9):** al seleccionar una pista melódica puedes ajustar en el inspector sus macros de sintetizador (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Tone, Vibrato, Vibrato Rate, Mix — Tone, Vibrato y Vibrato Rate añadidos en v1.2.4), que afectan al renderizado y se guardan con el proyecto; el instrumento «Sampler» carga muestras WAV / AIFF asignadas a un rango de altura con nota raíz, puntos de bucle y ruta relativa guardada (una muestra ausente solo silencia esa pista).
- **Host de plugins (v1.0):** los Audio Units de macOS (instrumentos y efectos nativos del sistema) se escanean, cargan y editan en **Plugins → Gestor de plugins…** (activar / desactivar, desinstalar solo de la lista de FarisMC, recuperar, volver a escanear); los plugins VST3 se escanean y cargan mediante el paquete `pedalboard` incluido. Los plugins de instrumento sustituyen al sintetizador interno de una pista melódica desde el inspector; hasta dos plugins de efecto de inserción por pista mediante **Plugins → Añadir efecto…** / **Editar efecto…** o los botones Añadir… / Parámetros… / Quitar del inspector. El editor de cada plugin expone todos sus parámetros y permite guardar, recuperar y eliminar preajustes por plugin. Los plugins se ejecutan en un subproceso trabajador aislado: sin plugins la aplicación funciona con normalidad y, si un plugin falla, falta o está desactivado, solo ese plugin se puentea mientras la barra de estado explica lo ocurrido; el proyecto se sigue editando y guardando.
- **Biblioteca de recursos (v1.0):** la pestaña **Biblioteca** del panel izquierdo incluye contenido original en cuatro categorías: 9 bucles de batería, 6 progresiones de acordes, 7 clips MIDI y 4 plantillas de proyecto. Escucha cualquier elemento, pulsa Insertar (o haz doble clic) para colocarlo en la pista actual o arrástralo al piano roll, la rejilla de batería, la vista de arreglo o la lista de pistas (las inserciones se ajustan a la rejilla; si la pista no es compatible se crea una nueva pista adecuada). Los elementos de plantilla (y tus propios archivos `.fmc`) inician un proyecto nuevo con **Nuevo desde plantilla** o doble clic. **Importar recursos** copia tus propios archivos WAV / AIFF / FLAC / MP3 / MIDI / `.fmc` a la biblioteca de usuario en `~/Library/Application Support/FarisMC/library/` (visible en **Mi biblioteca**) y el botón de carpeta la abre en Finder.
- **Reloj MIDI y puerto virtual (v1.0):** **MIDI → Salida de reloj MIDI (24 PPQ)** convierte a FarisMC en MIDI Clock Master y envía Start / Continue / Stop / Song Position Pointer y pulsos de 24 PPQ a todas las salidas MIDI, siguiendo la reproducción y los cambios de tempo; **MIDI → Puerto de salida MIDI virtual (FarisMC Out)** crea una fuente CoreMIDI a la que pueden conectarse otros programas. Un teclado MIDI externo puede grabarse en directo en la pista actual con la orden de grabación normal (R), sin usar el piano en pantalla.
- **Ableton Link (v1.0):** **MIDI → Activar Ableton Link (sincronización de pulso)** se une a una sesión de Link mediante el enlace `aalink` incluido y sincroniza solo el tempo y la fase de pulso (no se transmite audio); el menú MIDI muestra si Link está conectado, el tempo y el número de otros participantes.
- **Interoperabilidad (v1.0):** **Archivo → Exportar MIDI multipista en lote…** escribe el MIDI de todo el proyecto más un archivo MIDI por pista en una carpeta; **Archivo → Importar archivos MIDI en lote…** fusiona varios `.mid` como pistas; **Archivo → Exportar DAWproject…** exporta un paquete DAWproject 1.0 (`project.xml`, `metadata.xml`, audio incrustado en `audio/`) que otros programas compatibles con DAWproject pueden abrir.
- **Paquetes de extensión declarativos (v1.1):** los paquetes modernos ya no necesitan Python: basta un `pack.json` (formato 2) más muestras WAV o una carpeta de motor ONNX. Hay dos motores integrados: `samples` (muestras WAV con asignación por vocal o por nombre, transposición desde la nota raíz, escalado de velocidad, bucle y límites de registro) y `onnx-tts` (motor Kokoro ONNX + reafinado de tono con WORLD, en caché por letra). El asistente **Archivo → Crear paquete de extensión…** guía la elección de motor, metadatos y contenido y exporta un `.fmcpkg` / `.zip` compartible; **Archivo → Importar paquete de extensión…** instala al instante paquetes v2, Python heredados y mixtos (sin reiniciar): los declarativos van a `~/Library/Application Support/FarisMC/packs/<id>/`, las entradas y rutas inseguras se rechazan o se omiten, y los paquetes con `extensions/*.py` avisan de que contienen scripts ejecutables. El formato se documenta en `extensions/README.md`, hay plantillas listas para copiar en `packaging/templates/` y las extensiones Python antiguas siguen siendo totalmente compatibles.
- **Análisis de audio (v1.2):** **Archivo → Análisis de audio…** abre una ventana de tres pestañas totalmente sin conexión (NumPy + pyworld; nada se sube) que trabaja con un clip de audio del proyecto o un archivo WAV / AIFF / FLAC / MP3, calcula en segundo plano y aplica los resultados de forma reversible: **Separación de audio** divide una mezcla en 2 pistas (voz + acompañamiento) o 4 pistas (voz / batería / bajo / otro) y las añade como pistas de audio alineadas y/o exporta WAV de 24 bits; **Transcripción automática** convierte una melodía en pista de melodía (con opción de separar antes la voz, sensibilidad, cuantización 1/16–1/4 o libre, registro, instrumento destino y estimación de tonalidad) o la batería en pista de batería (opción de separar antes la batería → bombo / caja / charles / otros); **Reconocimiento de letras** detecta sílabas cantadas y clasifica sus vocales (a / e / i / o / u) para rellenar la letra de una pista vocal o de la pista melódica seleccionada y exportar un archivo Enhanced LRC.
- **Limpieza de ruido al grabar (v1.2):** el diálogo de grabación incluye **Procesamiento de ruido (dispositivo de grabación)**: la toma se limpia automáticamente al detener la grabación con un preajuste de escena — Desactivado, Voz, Habla, Instrumento, Ambiente o Fuerte — y un ajuste de intensidad; **Optimizar automáticamente** mide fondo de ruido, rango dinámico y zumbido de red y ajusta los parámetros; **Capturar ruido ambiente** graba 1,5 s de ruido de la sala; el **Modo profesional** muestra mezcla seco/procesado, fondo adaptativo, tamaño FFT (1024–4096), enlace estéreo, filtro pasa-altos (0–300 Hz, orden 2–6), eliminación de zumbido de 50/60 Hz con número de armónicos, puerta de ruido (umbral / ratio / ataque / retención / liberación / rango), eliminación de clics y de sibilancia. La vista comparativa superpone las formas de onda Original y Procesado y permite escuchar Original, Procesado y (en modo profesional) el ruido eliminado; la toma procesada se guarda como WAV de 24 bits, mientras que la monitorización en directo se mantiene sin procesar para reducir la latencia.
- **Canto natural para extensiones vocales (v1.2):** la voz neuronal y la voz real ahora renderizan frases completas en lugar de unir nota a nota: la letra continua se sintetiza una vez por frase con los límites de palabra tomados de las marcas de tiempo de tokens (Kokoro) o de un DTW de prefijo (motor ONNX), y se retemporiza a las duraciones de las notas según la saliencia por trama (más tiempo para las vocales, cierres y huecos entre palabras comprimidos), con deslizamientos de tono gaussianos de unos 60 ms, leve caída de ataque, vibrato que aparece y se desvanece en las notas largas, sonoridad suavizada entre notas, control de la respiración en altas frecuencias y una resonancia final natural; el registro automático mantiene la voz en su zona cómoda, los timbres dúo añaden un suave colchón de coro y `pack.json` admite ahora `speed` / `phrase_speed`. Una nueva API de frase `phrase_render` (`PhraseNote`) permite conectar modelos de canto dedicados. La demo original multivoz `examples/星光回声_原创多人声.fmc` (voz neuronal femenina / masculina, voz real y coro, 96 BPM, 16 compases, con exportación WAV) viene incluida en **Archivo → Proyectos de ejemplo**.
- **Proyectos:** abrir / guardar `.fmc`, importar proyecto (combinar pistas), archivos recientes (8), autoguardado y recuperación tras bloqueo.
- **Apariencia:** tema claro / oscuro / seguir el sistema; textos de la interfaz, descripciones emergentes, diálogos, menús y nombres de batería traducidos a seis idiomas (简体中文, English, العربية, Deutsch, Français, Español); el árabe cambia a diseño de derecha a izquierda.
- **Iconos:** iconos de línea Lucide (ISC) renderizados en tiempo de ejecución para adaptarse al color de primer plano del tema.
- **Proyecto de ejemplo:** `examples/柠檬风味_原创钢琴曲.fmc` — un arreglo completo de 24 compases con estrofa de voz masculina en inglés, sección de rap en japonés, coros, traducciones al chino por compás, un archivo `.lrc` bilingüe y un documento de letras / traducción; varias variantes de voz acompañan al proyecto, junto con la demo original multivoz `examples/星光回声_原创多人声.fmc` (16 compases, 96 BPM, voz neuronal femenina / masculina, voz real y coro, con WAV). En el DMG están integrados en la aplicación: ábrelos desde **Archivo → Proyectos de ejemplo**.
- **Extensiones:** las extensiones de voz / instrumento se encuentran en `~/Library/Application Support/FarisMC/extensions/` y también se carga automáticamente la carpeta integrada `assets/extensions/` de la aplicación (las copias del usuario tienen prioridad). La carpeta `extensions/` del repositorio contiene las tres extensiones incluidas en el DMG: `macos_voice.py` (macOS `say`), `sing_voice.py` (voz real + afinación de tono WORLD) y `neural_voice.py` (voz neuronal Kokoro-82M + WORLD). Consulta [`extensions/README.md`](extensions/README.md).
- **Rampas de tempo visuales:** en **Arreglo → Mapa de tempo y compás…**, ajusta la posición inicial de cada nodo por compás y tiempo dentro del compás (cualquier tiempo de la canción, no solo inicios de compás), elige **Mantener**, **Lineal** o **Suavizado entrada/salida** y observa la curva de BPM en vivo sobre la rejilla de compases; reproducción, cabezal, bucle y exportación WAV/MIDI siguen la rampa, y la exportación MIDI escribe eventos de tempo densos en los tramos.
- **Posiciones de nodos de tempo precisas al tiempo (v1.3.2):** la **Posición inicial** del mapa de tempo combina una casilla de compás y una de tiempo (precisión de 0,01 tiempo, paso de 0,25 tiempo, limitado a la duración del compás), de modo que los cambios de tempo pueden empezar en cualquier tiempo de la canción y no solo en los inicios de compás; la curva, la reproducción, el bucle, las exportaciones WAV / MIDI y la edición de compases siguen la posición fraccionaria.
- **Más formatos de exportación y cuadro de progreso (v1.3.3):** **Export Audio** ofrece ahora **WAV, FLAC, AIFF, OGG Vorbis y MP3**; MP3 y OGG permiten 128 / 192 / 256 / 320 kbps, y FLAC y AIFF 16/24 bits con dithering TPDF. Las exportaciones de audio y pistas muestran un **cuadro de progreso** modal con porcentaje en vivo, etapa actual y botón **Cancelar** (o Esc); cancelar detiene el render, limpia los archivos temporales y el destino se sigue reemplazando de forma atómica.
- **Pestañas de grabación Básico / Profesional y mandos giratorios (v1.3.4):** **Grabar audio…** separa los ajustes habituales en la pestaña **Básico** de todos los parámetros finos de reducción de ruido y la escucha del residuo en la pestaña **Profesional** (desaparecen **Más opciones** y la casilla **Modo profesional**); cada parámetro de ruido es un mando giratorio con casilla de valor editable (arrastrar, Mayús para pasos finos, rueda, Ctrl+rueda para pasos mayores, flechas, escritura directa, doble clic para restablecer), el preset / interruptor / reducción se sincronizan entre pestañas, y la desviación de tono por nota de la macro **Natural** se limita a ±3 cents para que piano y guitarra suenen naturales.
- **Automatización suave:** la **Interpolación** del editor de **Automatización** añade **Suavizado entrada/salida**, que dibuja curvas en S suaves entre puntos; la reproducción y la exportación usan los mismos valores smoothstep.
- **Compensación de latencia de plugins y dither:** la latencia de los plugins se mide automáticamente (latencia declarada de AU, respuesta al impulso de VST3) y se compensa en cadenas de inserción e instrumentos; la exportación WAV de 16/24 bits aplica por defecto dither TPDF determinista (casilla desactivable en el diálogo, desactivado en 32 bits flotante y MP3).
- **Reverb por convolución y sampler más suave:** la reverb integrada es una respuesta al impulso de convolución estéreo de dos bandas con reflexiones tempranas dispersas; el sampler remuestrea con interpolación cúbica Catmull-Rom para transposiciones más limpias.
- **Ajuste a referencia de mastering:** en **Archivo → Masterización…**, bajo **Ajuste a referencia**, carga un archivo de referencia (WAV / AIFF / FLAC / MP3), compara tras el análisis en segundo plano los espectros de la mezcla y la referencia en el gráfico y aplica con un clic las ganancias de EQ (graves / medios / agudos) y el objetivo de sonoridad sugeridos.
- **Comping de tomas y varias tomas:** clic derecho en un clip de audio → **Grabar nueva toma (desde el inicio del clip)…** para grabar durante la reproducción y luego **Comping de tomas / Gestionar…**: arrastra sobre cada fila de toma para elegir qué grabación suena en cada rango (ajuste 1/16, 1/8, 1/4 de tiempo, un compás o sin ajuste) y haz clic derecho en un tramo para restaurar el audio original; la línea de tiempo resalta en dorado las formas de onda de las tomas y los rangos usados. Las tomas y el comping siguen alineados tras dividir, recortar, copiar y borrar compases y se guardan con el proyecto (los archivos de toma ausentes se pueden reubicar y «Recopilar archivos» los incluye); cancelar descarta la toma recién grabada.
- **Automatización Bézier:** la **Interpolación** del editor de **Automatización** añade **Bézier** con dos manejadores arrastrables por tramo; reproducción y exportación siguen la misma curva cúbica, y los manejadores permanecen enlazados al añadir, mover o eliminar puntos.
- **Monitorización de baja latencia:** en **Grabar audio…**, marca **Monitorización de entrada** y elige el **Búfer de monitorización**: **Baja latencia (16 ms)** (predeterminado), **Estándar (32 ms)** o **Estable (64 ms)**; la entrada circula en bloques de 128 fotogramas por un búfer de jitter acotado con un fundido de 64 fotogramas sin clics, y se remuestrea suavemente en tiempo real si la frecuencia del dispositivo difiere de la del proyecto.
- **Exportación con sobremuestreo:** el diálogo de exportación añade **Sobremuestreo** (Desactivado / 2× / 4×) para exportación WAV, pistas y análisis previo — la mezcla se sobremuestrea para la limitación true-peak y se reconvierte con un remuestreador FFT con antialias para agudos más limpios; desactivado para MP3.
- **Variación natural por nota (v1.3.1):** el grupo **Instrument Parameters** del inspector añade **Natural** (0–100 %, 0 % por defecto = apagado): una variación determinista por nota de altura (hasta ±3 cents desde la v1.3.4), nivel (±1–3 dB), brillo, duración del resonar y un toque de ruido de ataque, para que las notas repetidas en guzheng, pipa, piano, guitarra y otros instrumentos ya no suenen idénticas; se guarda por pista en el proyecto.
- **Añadir compases antes o después de cualquier compás (v1.3.5–v1.3.6):** la barra de herramientas de la vista Arreglo incluye un botón destacado **＋ Añadir compás** que siempre abre un diálogo — elige cualquier compás de referencia, **Antes de este compás** o **Después de este compás**, y la cantidad (o añade al final). Todas las pistas de melodía, batería y audio se desplazan juntas, los compases insertados empiezan vacíos, se borra la selección de compases y la inserción se puede deshacer. Vuelve a hacer clic en un compás ya seleccionado de la regla (o pulsa Esc) para borrar la selección de rango. La longitud máxima es de 256 compases (8 por defecto). Los nombres de batería y los números #1–#24 se adaptan a cada idioma, y los botones Mute (M, rojo sólido) / Solo (S, dorado sólido) activos se ven claramente en temas claro y oscuro.
- **Eliminar compases y secciones (v1.3.5):** selecciona un rango de compases y pulsa Delete / Backspace (o clic derecho en la regla → Delete selected bars); Esc o volver a hacer clic en un compás seleccionado borra el rango. Elimina un marcador de sección con Delete section en el diálogo de edición, el menú contextual de la regla o la ventana Markers; secciones, acordes, nodos de tempo/compás y bucle se desplazan con los compases insertados o eliminados. La barra de herramientas principal incluye también botones Deshacer / Rehacer para todo el proyecto.
- **Selección con Mayús más clara en la rejilla de batería (v1.3.6):** los golpes seleccionados con Mayús+clic o Mayús+arrastrar muestran un relleno de acento con marca de verificación (azul en tema claro, azul lavanda en oscuro) y un recuadro de selección discontinuo más marcado.
- **Compases libres (v1.3.7):** el selector de compás de la barra de herramientas y el mapa de tempo y compás ofrecen ahora **6/8, 7/8, 9/8, 12/8 y 2/2** además de 4/4, 3/4, 2/4, 5/4 y 6/4, y **Personalizado…** con cualquier numerador de 1 a 32 y denominador 1, 2, 4, 8 o 16. La duración del compás se calcula según el denominador, y rejillas, regla, acentos del metrónomo, cuenta atrás de grabación, indicación de posición, pistas de automatización, importación / exportación MIDI y operaciones de estructura siguen el compás activo; los compases compuestos como 6/8, 9/8 y 12/8 acentúan cada tercer corchea, y el campo de compás del mapa es editable para escribir un compás directamente.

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
- **Extensiones:** el DMG ya incluye `macos_voice.py` y `sing_voice.py`, así que las voces del sistema y las voces reales están disponibles nada más instalar, sin pasos adicionales; `neural_voice.py` también se incluye y funciona al instalar el motor ligero con un clic en **Archivo → Descargar el motor de voz neuronal…** (unos 121 MB; el mismo zip también puede importarse manualmente desde Archivo → Importar paquete de extensión…); en una copia del código fuente con `kokoro` (PyTorch) se usa en su lugar el modelo en proceso. Para añadir o sustituir extensiones tú mismo, ejecuta `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"`, copia allí archivos de `extensions/` y reinicia FarisMC (las copias del usuario tienen prioridad sobre las integradas; si defines `FARISMC_EXTENSIONS_DIR` solo se escanea esa carpeta). Los instrumentos de extensión aparecen al final de las listas de instrumentos. Una extensión con errores se registra en el informe y nunca rompe la aplicación; las pistas que usan un instrumento de extensión recurren a Electric Piano También puedes importar un paquete de voces `.zip` directamente desde **Archivo → Importar paquete de extensión…** (se instala en tu carpeta de extensiones y se recarga al instante, sin reiniciar; una extensión con el mismo nombre sustituye a la copia integrada); `uv run python packaging/build_voice_pack.py` genera paquetes compartibles para las tres extensiones (`dist/FarisMC-voice-pack-neural-<versión>.zip` y `dist/FarisMC-voice-pack-bundle-<versión>.zip`), y `uv run python packaging/build_neural_runtime.py` construye `dist/FarisMC-voice-pack-neural-runtime.zip`, el paquete autónomo con Python 3.12 reubicable + modelo ONNX Kokoro (unos 121 MB) que se instala en `~/Library/Application Support/FarisMC/runtimes/neural/`. si se elimina la extensión. Consulta [`extensions/README.md`](extensions/README.md).

## Estructura del proyecto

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
extensions/               Extensiones de voz integradas (incluidas en el DMG)
examples/                 Example projects, lyrics and audio exports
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
- **aalink** ([aalink](https://pypi.org/project/aalink/), GPL-3.0-or-later) — enlace de Python para Ableton Link usado para la sincronización de tempo y fase de pulso.
- **pedalboard** ([pedalboard](https://pypi.org/project/pedalboard/), GPL-3.0) — alojamiento de plugins VST3 usado por el worker de plugins.
