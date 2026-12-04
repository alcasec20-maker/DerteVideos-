# DerteVideos

**Una instrucción entra. Un vídeo producido sale.**

DerteVideos es un estudio de producción de vídeo con IA: interpreta instrucciones en lenguaje natural, genera un plan de producción (blueprint), monta el material, subtitula, mezcla el audio, renderiza en servidor, pasa un control de calidad automático y deja el vídeo listo por plataforma.

Este repositorio contiene la **Fase 1 (núcleo de la plataforma)** funcionando de punta a punta, más la arquitectura y la hoja de ruta de las fases 2–6. El estado exacto de cada función está en [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md). Nada se presenta como funcional si no lo es.

## Qué funciona hoy

- Cuentas con email y contraseña (scrypt, sesión en cookie HttpOnly, protección anti-CSRF, límite de intentos).
- Proyectos con modo supervisado o autónomo, modo de calidad y presupuesto máximo.
- Subida de vídeo, imagen y audio por streaming, con análisis automático: ffprobe, clasificación honesta de calidad (4K nativo/1080p/720p/SD), miniatura, proxy de 540p, detección de planos y de silencios.
- Registro de licencias para cada archivo subido.
- **Centro de mando IA**:
  - Si das una instrucción de producción, genera un blueprint de 20 secciones, cada una con su estado real (listo, requiere Claude, falta material o fase futura).
  - Si das una instrucción de edición («quita los primeros 3 segundos», «hazlo 5 segundos más corto», «mueve la segunda escena al principio», «pon los subtítulos arriba»), modifica el timeline.
- Edición automática:
  - Elimina silencios en el material con voz.
  - Corta por planos el material de recurso (B-roll).
  - Ajusta el resultado a la duración objetivo.
  - Si hay voz en off, sincroniza el montaje con ella.
  - Coloca la música con ducking bajo la voz.
  - Genera los subtítulos a partir del guion.
- Timeline versionado: pista principal magnética, pistas de audio y subtítulos. Admite añadir, mover, recortar, dividir y quitar clips, además de silenciar, ocultar o bloquear pistas. Usa concurrencia optimista y guarda el historial.
- Render con FFmpeg en 9:16, 16:9, 1:1 y 4:5, a 720p, 1080p o 4K y de 24 a 60 fps:
  - Subtítulos incrustados que respetan la zona segura de cada formato.
  - Mezcla con ducking y normalización a −14 LUFS.
  - Exportación del archivo SRT.
- Informe de calidad que nunca llama «4K nativo» a material reescalado.
- Control de calidad automático: resolución, fps, duración, audio, fotogramas negros o congelados, sonoridad, true peak y límites de plataforma. Da una puntuación de 0 a 100.
- Cola de trabajos persistente: prioridades, reintentos con backoff, recuperación si un worker cae y cancelación. Puedes cerrar la app y recibes un aviso cuando el render termina.
- Costes:
  - Estimación de cada trabajo antes de ejecutarlo.
  - Bloqueo de cualquier trabajo que supere el presupuesto.
  - Registro de los costes reales.

## Arranque rápido

Requisitos: Python 3.11 o superior y FFmpeg 6 o superior (con libx264 y libass).

```bash
cd backend
pip install -r requirements.txt
cp ../.env.example ../.env   # rellena DV_SECRET_KEY y, si quieres, ANTHROPIC_API_KEY / OPENAI_API_KEY
../scripts/dev.sh            # API en http://localhost:8000 + 1 worker
```

O con Docker: `docker compose up --build`.

Tests: `cd backend && python -m pytest -q`. Son 26 tests e incluyen renders reales con FFmpeg.

## Estructura

```
backend/dertevideos/
  api/app.py          API HTTP (Starlette) + servidor de la UI
  web/                Interfaz del estudio (HTML/CSS/JS sin dependencias)
  jobs/               Cola persistente, worker y handlers
  media/              ffprobe, render FFmpeg, subtítulos ASS/SRT, análisis, QC
  planner/            Intérprete por reglas, planificador Claude, blueprint, costes
  providers/          Proveedores externos (TTS)
  timeline.py         Modelo de timeline y operaciones de edición
  migrations/         Esquema SQL
backend/tests/        Suite pytest
```

## Documentación

[ARCHITECTURE](ARCHITECTURE.md) · [ROADMAP](ROADMAP.md) · [DEVELOPMENT_STATUS](DEVELOPMENT_STATUS.md) · [API_INTEGRATIONS](API_INTEGRATIONS.md) · [SECURITY](SECURITY.md) · [COST_ESTIMATES](COST_ESTIMATES.md) · [DATABASE_SCHEMA](DATABASE_SCHEMA.md) · [TECH_DEBT](TECH_DEBT.md)
