# Hoja de ruta

La complejidad se estima en semanas de trabajo de una persona (S = 1–2, M = 3–5, L = 6–10, XL = más de 10).

## Fase 1: Núcleo de la plataforma ✅ (base completada; ver DEVELOPMENT_STATUS)

Incluye autenticación, panel, proyectos, subida por streaming, almacenamiento, centro de mando IA, cola de trabajos, render con FFmpeg a 1080p y 4K, timeline básico, subtítulos básicos, edición automática básica, control de calidad, costes y presupuesto.
**Queda pendiente:**
- Verificar en vivo el TTS de OpenAI y el planificador Claude.
- Driver de S3.
- Adaptador de Postgres.

## Fase 2: Editor IA (L–XL)

- **Frontend:** migración a Next.js + TypeScript. Timeline con drag & drop, trim con el ratón, waveforms, miniaturas por fotograma y zoom.
- **Previsualización:** proxies en el navegador mediante WebCodecs y renders de previsualización a 540p.
- **Análisis:** ASR con timestamps por palabra (Whisper o Deepgram) para obtener subtítulos exactos, subtítulos karaoke y búsqueda por lo que se dice.
- **Búsqueda semántica:** embeddings de fotogramas (CLIP/SigLIP) y descripciones con un modelo de visión. Ejemplo: «la escena del coche rojo derrapando».
- **Edición:** pistas de superposición (PiP), transiciones (xfade), J-cuts y L-cuts, speed ramping, reencuadre inteligente con seguimiento de caras (MediaPipe) y sincronización con el beat (detección de onsets).
- **Efectos:** LUTs (lut3d), etalonaje, grano, viñeta, glow y estabilización (vidstab). Arquitectura de librería de efectos con parámetros y keyframes.
- **Audio:** biblioteca de música licenciada, efectos de sonido, reducción de ruido (afftdn/arnndn) y EQ de voz.
- **Calidad:** QC de subtítulos (comparación con el ASR), detección de marcas de agua y de metraje repetido.

## Fase 3: Animación IA (XL)

- Motion graphics con plantillas parametrizadas (Remotion en un worker Node, o Lottie): tipografía cinética, infografías, mapas, gráficos y flechas.
- Proveedores de imagen IA: OpenAI Images y Stable Diffusion/ComfyUI autoalojado.
- Proveedores de vídeo IA (Runway, Luma, Kling, Veo…), conectados solo con cuenta y API confirmadas. Cada uno tendrá su adaptador, su estimación de coste y su guardia de presupuesto.
- Escenas 3D con Blender headless en workers GPU (render Eevee/Cycles).
- Decisor de origen de cada escena: stock, material del usuario, imagen generada, vídeo generado, animación o 3D, según el coste y la calidad esperada.

## Fase 4: Material de stock (M–L)

- Conectores de Pexels y Pixabay (API oficial y gratuita, requiere atribución en algunos casos).
- Conector de Envato. Sin API pública de descarga para Elements, por eso se ve en detalle en API_INTEGRATIONS.md.
- Búsqueda, vista previa, descarga autorizada, registro de licencias con origen, ID y tipo de licencia, y trazabilidad de uso por render.

## Fase 5: Redes sociales (L)

- YouTube Data API v3: OAuth, subida reanudable, programación y miniaturas.
- TikTok Content Posting API: requiere auditoría de la app para publicar en público.
- Instagram Graph API para Reels (cuenta profesional y página de Facebook) y publicación en páginas de Facebook.
- Calendario de publicación. Confirmación explícita de destinos y horarios antes de publicar.

## Fase 6: Autonomía total (L)

- Encadenado completo con autocorrección: el QC detecta problemas, se aplican correcciones automáticas y se vuelve a renderizar.
- Re-edición específica por plataforma: gancho, duración, ritmo y posición del CTA (no solo recortar el encuadre).
- Recorte inteligente de podcasts y entrevistas en clips: puntuación de momentos con LLM sobre la transcripción.
- Perfiles de estilo y memoria creativa por usuario.
- Analítica de rendimiento conectada a las APIs de cada red.

## Prioridad del MVP comercial

1. Fase 1 terminada, con Postgres y S3.
2. ASR y subtítulos exactos (Fase 2).
3. Recorte de podcasts en clips, la función con más demanda.
4. Publicación en YouTube (la API más abierta).
5. Editor Next.js.
6. Pexels.
7. Motion graphics.
