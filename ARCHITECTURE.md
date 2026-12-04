# Arquitectura de DerteVideos

## 1. Principios

1. **Lo pesado ocurre en servidor.** El navegador solo muestra la interfaz, sube archivos, reproduce previsualizaciones y descarga resultados.
2. **Todo trabajo caro es asíncrono.** Cada trabajo es una fila persistente con progreso, reintentos y coste.
3. **Separación entre decidir y ejecutar.**
   - El agente IA solo produce *planes* (blueprints) y *operaciones de timeline*.
   - Los workers ejecutan esas operaciones de forma determinista.
   - El render nunca depende de lo que «diga» un modelo.
4. **Parámetros duros por reglas, creatividad por LLM.** Duración, plataformas, aspecto, resolución, fps y permiso de publicación se extraen con reglas verificables. Guion, gancho, storyboard y metadatos los escribe Claude.
5. **Honestidad del sistema.**
   - Cada sección del plan declara su estado.
   - El informe de calidad distingue lo nativo de lo reescalado.
   - Ningún proveedor devuelve resultados simulados.
6. **Proveedores intercambiables.** LLM, TTS, generación de imagen y vídeo, stock y redes sociales viven detrás de interfaces.

## 2. Vista de componentes

```
            ┌──────────────────────────── Navegador ────────────────────────────┐
            │  UI del estudio: panel · centro de mando · material · editor ·    │
            │  render y calidad · costes   (sondeo de trabajos / avisos)        │
            └───────────────┬───────────────────────────────────────────────────┘
                            │ HTTPS (cookie HttpOnly + cabecera anti-CSRF)
            ┌───────────────▼──────────────┐
            │  API (Starlette/ASGI)        │  auth · proyectos · subida streaming
            │  - Intérprete por reglas     │  timeline versionado · comandos IA
            │  - Planificador Claude ──────┼──► Anthropic Messages API
            │  - Estimador / guardia coste │
            └──────┬──────────────┬────────┘
                   │              │
          ┌────────▼──────┐  ┌────▼─────────────────┐
          │ Base de datos │  │ Almacenamiento objetos│  (local → S3 compatible)
          │ (SQLite→PG)   │  │ originales · proxies  │
          │ incl. cola    │  │ miniaturas · renders  │
          └────────▲──────┘  └────▲─────────────────┘
                   │ claim / heartbeat / resultado
          ┌────────┴──────────────┴───────────────────────────┐
          │ Workers (N procesos/contenedores)                  │
          │  ingest_asset · auto_edit · render · tts ·        │
          │  execute_blueprint      (FFmpeg / libass / x264)  │
          │  futuro: workers GPU (NVENC, generación, Blender) │
          └───────────────────────────────────────────────────┘
```

## 3. Flujo «una instrucción → vídeo»

1. `POST /api/projects/{id}/command`
2. `parse_edit()`: si la instrucción es una edición, se aplica una operación pura sobre el timeline y se guarda como versión N+1.
3. Si no lo es, `parse_request()` produce un `ProductionRequest` determinista.
4. Si hay `ANTHROPIC_API_KEY` y el presupuesto lo permite, `plan_with_claude()` aporta la parte creativa.
5. `build_blueprint()` genera las 20 secciones con su estado, el coste estimado y el tiempo estimado.
6. En modo supervisado, el usuario aprueba el plan. En modo autónomo, o con «ejecutar ya», se encola directamente.
7. `execute_blueprint` monta el timeline:
   - Selecciona los segmentos.
   - Elimina silencios y corta por planos.
   - Ajusta la duración.
   - Coloca voz y música.
   - Genera los subtítulos.
   Después encola un `render` por cada relación de aspecto.
8. `render`:
   1. Valida el timeline.
   2. Aplica la guardia de presupuesto.
   3. Construye un único grafo de filtros FFmpeg.
   4. Codifica con x264.
   5. Ejecuta el control de calidad.
   6. Guarda el resultado como asset.
   7. Registra el coste real.
   8. Envía el aviso.

## 4. Modelo de timeline (Fase 1)

- **V1, pista principal magnética:** los clips se reproducen uno tras otro según el orden de la lista. La edición en ripple viene dada por el propio modelo.
- **Pistas de audio:** clips con posición absoluta (`start`). Roles: `voiceover`, `music` y `sfx`.
- **Subtítulos:** cues con tiempo y un `SubtitleStyle` único.
- **Ajustes:** aspecto, resolución y fps. El render puede sobrescribir aspecto y resolución por plataforma.
- **Campos reservados:** `transition_in` y `effects` en cada clip, para la Fase 2.
- **Versionado:** cada cambio crea una versión inmutable (`timelines.version`). La API exige `base_version` para evitar sobrescrituras entre pestañas o entre el usuario y la IA.

Cuando lleguen las pistas de superposición y los keyframes (Fase 2), el modelo se exportará a **OpenTimelineIO** para que haya intercambio con otras herramientas.

## 5. Render

Un grafo de filtros por render:

```
clip_i ─► scale (cover|contain, lanczos) ─► setsar ─► fps ─► trim ─┐
audio_i (o silencio) ─► aresample 48k ─► volume ─► pad ────────────┤ concat ─► [vcat][acat]
pistas audio ─► adelay(start) ─► bus voz / bus música
bus música ─sidechaincompress(bus voz)─► + bus voz ─► loudnorm(−14 LUFS, −1.5 dBTP)
[vcat] ─► ass (libass, márgenes de zona segura por formato) ─► x264 CRF (por modo de calidad)
```

- Se codifica con preset `veryfast` por defecto (`DV_FFMPEG_PRESET`). Hay un CRF distinto para cada modo de calidad: económico 24, equilibrado 21, profesional 18 y máximo 16.
- El progreso se lee de `-progress pipe:1` y alimenta el heartbeat del trabajo.
- **Informe de calidad:** compara el lado corto de cada fuente con el de la salida. Si alguna fuente es menor, la etiqueta dice «NO es 4K nativo» e indica qué clips se reescalaron y con qué método (lanczos, sin IA).
- **Tecnologías evaluadas:**
  - **Remotion** (vídeo con React): candidato para los motion graphics de la Fase 3. Requiere licencia de empresa a partir de cierto tamaño.
  - **WebCodecs/WebGPU**: solo para previsualización en el navegador, nunca para el render final.
  - **Blender**: escenas 3D en workers GPU.

## 6. Cola de trabajos

- Tabla `jobs`. La reclamación es atómica con `UPDATE … WHERE id=(SELECT … ORDER BY priority DESC, created_at) RETURNING *`. En Postgres será `FOR UPDATE SKIP LOCKED`.
- **Lease:** `locked_at` se renueva con cada heartbeat. Si el lease caduca (por defecto 600 s), cualquier worker puede reclamar el trabajo.
- **Reintentos:** backoff exponencial de 5 s, 10 s, 20 s… con un máximo de 300 s. Los errores permanentes, como una entrada inválida, falta de presupuesto o un proveedor sin configurar, no se reintentan.
- **Cancelación:** marca `cancelled`. El siguiente heartbeat del worker lanza `JobCancelled` y aborta el trabajo.
- **Por qué no Redis/Celery en la Fase 1:** con una cola en la base de datos hay un servicio menos y se conserva la atomicidad entre «crear el render» y «encolarlo». La interfaz `JobQueue` permite migrar a BullMQ o Celery cuando el volumen lo justifique (más de unos 50 trabajos por segundo).

## 7. Despliegue objetivo en la nube

| Capa | Fase 1 (ahora) | Producción |
|---|---|---|
| API | uvicorn | Contenedores detrás de un balanceador (Fly.io, Cloud Run o ECS) |
| BD | SQLite WAL | PostgreSQL gestionado (Supabase, Neon o RDS) |
| Almacenamiento | disco local | S3, R2 o GCS con URLs firmadas para subida y descarga directas |
| Workers CPU | 1 proceso | Contenedores autoescalados según la profundidad de la cola |
| Workers GPU | — | Pool aparte (RunPod, Modal o Lambda) para NVENC, generación y Blender |
| Avisos | in-app | + email y web push |
| Observabilidad | logs | OpenTelemetry, métricas de cola y alertas de coste |

**Autoescalado:** el número deseado de workers se calcula como `ceil(trabajos_en_cola_ponderados / objetivo_por_worker)`, con mínimo y máximo por tipo. Los workers GPU escalan a cero.

## 8. Stack elegido y por qué se aparta de la sugerencia del master prompt

- **Backend: Python con Starlette.** Starlette es la base de FastAPI. Se usó directamente porque este entorno de construcción no permitía instalar paquetes. Migrar a FastAPI (validación automática y OpenAPI) es directo y está en TECH_DEBT.
- **Frontend: SPA sin dependencias en la Fase 1.** Sin npm disponible, se priorizó una UI real que funciona hoy. La migración a **Next.js + React + TypeScript** está planificada para la Fase 2, cuando el editor de timeline necesite drag & drop, waveforms y previsualización con WebCodecs.
- **Un solo lenguaje en el servidor (Python).** Medios, IA y API comparten modelos (Pydantic). Un servicio Node solo se justificaría para la previsualización con Remotion.
