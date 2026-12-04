# Estado del desarrollo

Última actualización: 2026-12-04 · Fase actual: **1 (núcleo)**

Leyenda: ✅ implementado y probado · 🟡 implementado sin verificar en vivo · ⏳ planificado · ❌ no empezado

## Verificación

- `python -m pytest -q`: **26 tests superados**. Incluyen renders reales con FFmpeg (9:16 con subtítulos, voz y música; 16:9 a 720p), análisis de silencios y planos, control de calidad sobre vídeos defectuosos, aislamiento entre usuarios, anti-CSRF, guardia de presupuesto, reintentos y recuperación de la cola.
- Prueba en navegador real (Chrome headless):
  1. Registro.
  2. Creación de proyecto.
  3. Subida de 3 archivos.
  4. Análisis.
  5. Instrucción en lenguaje natural.
  6. Blueprint.
  7. Aprobación.
  8. Montaje automático.
  9. Render a 1080×1920.
  10. Control de calidad con 100/100.
  11. Aviso «Render listo».

  Sin errores de JavaScript.

## Funciones

| Área | Función | Estado | Notas |
|---|---|---|---|
| Auth | Registro, login, logout, borrado de cuenta | ✅ | scrypt, JWT HS256 en cookie HttpOnly SameSite=Strict |
| Auth | OAuth / SSO | ⏳ | Fase 5 para redes; SSO bajo demanda |
| Proyectos | CRUD, modo supervisado/autónomo, calidad, presupuesto | ✅ | |
| Subida | Streaming con límite de tamaño y SHA-256 | ✅ | Subida directa a S3 con URL firmada: pendiente |
| Almacenamiento | Local | ✅ | S3 compatible ⏳ |
| Análisis | ffprobe, clase de calidad, miniatura, proxy de 540p | ✅ | |
| Análisis | Planos (scdet) y silencios (silencedetect) | ✅ | |
| Análisis | ASR, visión, búsqueda semántica | ⏳ | Fase 2 |
| Licencias | Registro por archivo subido | ✅ | Proveedores de stock en la Fase 4 |
| Agente | Intérprete de producción por reglas (ES/EN) | ✅ | duración, plataformas, aspecto, resolución, fps, idioma, tono, publicación, presupuesto |
| Agente | Comandos de edición en lenguaje natural | ✅ | recortar inicio, acortar, ajustar duración, mover o eliminar escena, subtítulos, silenciar |
| Agente | Planificador creativo con Claude | 🟡 | Implementado contra el contrato de la API. No probado en vivo (sin red en el entorno de construcción) |
| Agente | Blueprint de 20 secciones con estado por sección | ✅ | |
| Edición | Auto-montaje: eliminación de silencios, cortes por plano, ajuste de duración, voz y música | ✅ | |
| Timeline | Versionado, operaciones de edición, concurrencia optimista | ✅ | |
| Timeline | Superposiciones, transiciones, keyframes | ⏳ | Fase 2 |
| Render | FFmpeg x264, 4 formatos, 720p/1080p/4K, 24–60 fps | ✅ | |
| Render | Subtítulos ASS con zona segura, SRT | ✅ | Timing proporcional al guion (sin ASR) |
| Render | Ducking y loudnorm a −14 LUFS | ✅ | |
| Render | NVENC (GPU) | 🟡 | Ruta de código presente; requiere worker con GPU |
| Render | Informe de calidad nativa o reescalada | ✅ | |
| QC | Resolución, fps, duración, audio, negros, congelados, LUFS, true peak, límite de plataforma | ✅ | Límites de plataforma por verificar periódicamente |
| Cola | Prioridades, reintentos, lease, cancelación, avisos | ✅ | |
| Costes | Estimación, guardia de presupuesto, coste real de CPU | ✅ | Precios = supuestos configurables |
| Voz | TTS de OpenAI | 🟡 | Sin verificar en vivo. La UI aún no tiene botón de TTS (solo el trabajo `tts` en la API interna) |
| Voz | Clonación de voz | ⏳ | Solo con consentimiento verificable |
| Stock | Envato, Pexels, Pixabay… | ⏳ | Fase 4 |
| Generación | Imagen, vídeo y animación IA | ⏳ | Fase 3 |
| Redes | YouTube, TikTok, Instagram, Facebook | ⏳ | Fase 5. Las peticiones de publicación se registran en el blueprint pero **no se publica nada** |
| UI | Panel, centro de mando, material, editor, render y calidad, costes, avisos | ✅ | SPA sin dependencias; Next.js en la Fase 2 |

## Desviaciones conscientes del master prompt

- **Nombre:** DerteVideos (no «AI Video Studio»).
- **Stack:** Starlette en lugar de FastAPI y una SPA vanilla en lugar de Next.js. Motivo: entorno de construcción sin acceso a npm ni pip. Ver ARCHITECTURE §8.
- **Cola:** en base de datos, en lugar de Redis/Celery. Motivo: un servicio menos en la Fase 1. La interfaz es intercambiable.
- **Versiones por plataforma:** en la Fase 1 cada versión es un render con otro encuadre (cover crop). La re-edición inteligente por plataforma, que el prompt exige, es un objetivo de la Fase 6 y no se presenta como hecha.

## Fase 2 — Producción autónoma multiagente (2026-12-04)

Verificado: 31 tests (incluye producción completa de punta a punta con dobles de prueba solo para los servicios externos, reutilización de biblioteca con ahorro, bloqueo por presupuesto y reanudación) y flujo completo en Chrome con 2 workers en paralelo.

| Área | Estado | Notas |
|---|---|---|
| Orquestador DAG persistente, paralelo, reintentos, caché de segmentos, reanudación, cancelación | ✅ | `agents/orchestrator.py` |
| 12 agentes con instrucciones, salidas JSON Schema y memoria compartida | ✅ | lógica real; la parte LLM requiere ANTHROPIC_API_KEY |
| Claude con salida estructurada (tool use forzado) | 🟡 | sin prueba en vivo |
| Investigación con Wikipedia (ES/EN) y trazabilidad de fuentes | 🟡 | requiere red en el servidor |
| ElevenLabs con timestamps / OpenAI TTS + alineación Whisper / estimación offline | 🟡/✅ | proveedores sin verificar en vivo; estimación offline probada |
| Biblioteca persistente: dedupe SHA-256 + dHash, búsqueda TF-IDF por n-gramas, licencias por proyecto, historial, ahorro | ✅ | embeddings semánticos: pendiente |
| Wikimedia Commons, Pexels, Pixabay, Internet Archive, Envato Market | 🟡 | filtran licencias NC/ND; sin verificar en vivo |
| Envato Elements | ✅ importación + cola de adquisición | sin API pública de descarga: no se automatiza |
| OpenAI Images / Runway image→video | 🟡 | con guardia de presupuesto y reutilización previa |
| Motor gráfico propio: títulos, citas, cronologías, mapas animados (rutas, marcadores, cámara) | ✅ | mapa real si hay mapa base equirectangular; si no, esquemático (se informa) |
| Blender (parallax 2.5D por capas) | 🟡 | no instalado en este entorno; escenas 3D complejas requieren modelos externos |
| Render por escenas: movimientos de cámara, cortes en pausas de la voz, velocidad, etalonaje LUT, viñeta/grano, rótulos animados | ✅ | |
| Montaje: transiciones xfade, J-cuts, música con crossfade y ducking, EQ/compresión de voz, −14 LUFS, SRT/VTT por palabra | ✅ | |
| QC integrado: negros, congelados, repetición visual, resolución; corrección solo del fragmento afectado | ✅ | revisión histórica/narrativa vía LLM |
| Música: biblioteca → Internet Archive → pad procedural (calidad básica, se informa) | ✅ | |
| Presupuestos por producción/agente/proveedor, tokens, coste por escena, ahorro, objetivo mensual 150 € | ✅ | precios = supuestos configurables |
| UI: centro de producción, agentes, storyboard, progreso/ETA, biblioteca, proveedores (claves cifradas), resultado | ✅ | |

Bloqueos externos reales: sin red ni claves en el entorno de construcción (no se pudo verificar ningún proveedor en vivo); Blender no instalado; sin modelo de profundidad para parallax de fotos; Envato Elements sin API de descarga.

## Fase 3 — Proveedores reales (2026-12-04)

| Proveedor | Estado | Verificación |
|---|---|---|
| Anthropic (Claude) | ✅ operativo | Conectividad + salida estructurada en vivo (`output_config.format`) con los esquemas de Director y Storyboard; modelos `claude-sonnet-5-5` / `claude-opus-5-5` |
| OpenAI | 🟡 integrado | El proxy del entorno de construcción bloquea api.openai.com; verificar con `python -m dertevideos.providers.check` en el servidor |
| Pixabay | 🟡 integrado (principal) | Igual (bloqueado por el proxy) |
| ElevenLabs | 🟡 integrado (principal) | Igual |
| Runway | 🟡 integrado (principal vídeo) | Igual |

Nuevo: presupuestos editables (mensual 150 €, 35 €/documental, límites por proveedor) con reservas atómicas para trabajos concurrentes; embeddings OpenAI + búsqueda híbrida; catalogación y cribado visual de candidatos; miniaturas generadas; revisión visual del máster; voz española automática, continuidad entre escenas, caché de narraciones y regeneración por escena; selección automática de modelo en Runway; Pixabay prioritario con preferencia 4K; despliegue cloud (`deploy/`) con FFmpeg, Blender, workers CPU/GPU (NVENC) y HTTPS. Pendiente: adaptador PostgreSQL y almacenamiento S3 (hoy SQLite WAL + volumen persistente).
