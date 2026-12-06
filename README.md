# Clásicos de la Literatura Rusa

Este repositorio contiene dos partes:

1. **Russian Classics Engine** (`core/`, `main.py`) — un pipeline en Python que genera
   automáticamente un Short vertical (9:16) por día sobre un clásico de la literatura rusa
   y lo sube a YouTube. Basado en la arquitectura de `slavic-horror-engine`.
2. **App React + Vite** (`src/`) — herramienta web para previsualizar y editar guiones.

## Russian Classics Engine

El pipeline hace lo siguiente cada día (ver `.github/workflows/daily-classic.yml`):

1. **Historia** — genera un guion en español con Gemini (`GEMINI_API_KEY`). Si no hay clave,
   usa una historia de reserva local.
2. **Imágenes** — genera una ilustración distinta por escena con SD-Turbo en CPU. Si una ilustración falta o es inválida, no se publica el vídeo.
3. **Voz** — narración con TTS (gTTS por defecto, o edge-tts).
4. **Sonido** — capas de ambiente/acentos sintetizadas.
5. **Subtítulos** — quemados en el vídeo + archivo `.srt`.
6. **Vídeo** — render 1080x1920 con MoviePy/FFmpeg.
7. **Publicación** — sube el vídeo a YouTube (`youtube_uploader.py`).

### Uso local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# opcional: export GEMINI_API_KEY=...   export TOPIC="Anna Karénina de Lev Tolstói"
python main.py
```

Los resultados quedan en `output/` (`video.mp4`, `thumbnail.jpg`, `subtitles.srt`,
`youtube.txt`, `metadata.json`).

### Tests

```bash
pip install pytest
pytest
```

### Configuración

Edita `settings.yaml`: lista de obras (`story.topics`), voz, vídeo y subtítulos.

### Secrets de GitHub Actions (canal de YouTube)

- `GEMINI_API_KEY` (o `GEMINI_API_KEYS` separadas por coma)
- `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`

Para obtener el refresh token de **este** canal, ejecuta una vez en local:

```bash
python youtube_auth.py ruta/al/client_secret.json
```

## App React + Vite

```bash
npm install
npm run dev
```

### Ilustraciones en local
Instala PyTorch CPU y las dependencias de imágenes:
`python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.7.1`
y `python -m pip install -r requirements-images.txt`.
Los pesos públicos de [SD-Turbo](https://huggingface.co/stabilityai/sd-turbo) y su
clasificador de seguridad visual se descargan en el primer uso. No se usa un API de imágenes, una clave ni
crédito de generación. Para usar pesos ya descargados sin red, configura
`CLASSIC_IMAGE_MODEL_DIR` con el directorio del modelo y `CLASSIC_IMAGE_SCREEN_DIR` para el clasificador. Revisa la licencia si
cambian los fines no comerciales del proyecto.

La voz española de Piper se sintetiza localmente. Su modelo público
[es_ES-davefx-medium](https://huggingface.co/rhasspy/piper-voices/tree/b145f2ac26522d6a2ccde0164b7b0e48b1e3199c/es/es_ES/davefx/medium)
se mantiene como la voz principal. La apertura y el cierre usan la voz femenina de Sharvard; tres escenas centrales usan la voz masculina. Los dos modelos se descargan al primer uso. Si se configura `CLASSIC_PIPER_MODEL_DIR`, el directorio debe contener los archivos `.onnx` y `.onnx.json` de DaveFX y Sharvard.
Para reprocesar un guion ya listo sin pasar por Gemini:
`CLASSIC_STORY_FILE=scripts/fixtures/corazon-de-perro.json python main.py`.
