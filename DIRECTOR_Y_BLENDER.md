# Director de producción y Blender

## Director de producción (Anthropic Managed Agent)
El agente «DerteVideos Production Director» (`agent_01WgVo35Vb6nUP6EFJSP4NQ9`), creado en Claude Console, se conecta mediante la API oficial de Managed Agents (beta `managed-agents-2026-04-01`).

- **Una sesión por producción.** El agente original no se modifica: las herramientas de DerteVideos se añaden solo a cada sesión (`agent_with_overrides`).
- **Herramientas, ejecutadas en el servidor de DerteVideos y nunca en el sandbox de Anthropic:**
  - `dv_production_status`, `dv_read`, `dv_library_search`, `dv_providers`, `dv_note`
  - `dv_scene_change`: cambia una escena dentro del presupuesto y del límite por cambio.
  - `dv_retry`: reanuda la producción sin repetir trabajo.
  - `dv_render_3d`: genera un plano con Blender.
  - `dv_media_probe`: inspecciona un vídeo con FFprobe.
- **Aprobaciones:** el director no puede aprobar el análisis de mercado ni el estilo visual. Esas decisiones son siempre tuyas.
- **Cuándo interviene:**
  - al aprobar el mercado;
  - si la producción se bloquea o falla;
  - al entregar el documental;
  - cuando le escribes desde el Live Studio.
- **Coste:** cada sesión tiene un tope real de gasto (por defecto 3 US$). Su coste (`usage.list_cost`) se registra en el libro de costes de la producción.
- **Configuración:** en Ajustes → Director de producción, o con `ANTHROPIC_AGENT_ID` en `.env`. El entorno de ejecución se reutiliza (`dertevideos-production-env`) o se crea automáticamente.

## Blender (motor 3D local, gratuito)
- Usa la instalación del contenedor (Debian bookworm: Blender 3.4) y se detecta automáticamente. `DV_BLENDER_BIN` es opcional.
- **Plantilla controlada:** la IA solo produce datos JSON validados (primitivas, presets arquitectónicos, personajes estilizados, terreno, texto 3D, modelos de la biblioteca GLB, GLTF, FBX u OBJ, luces, cámaras y keyframes). Un script fijo (`media/blender/bpy_runner.py`) construye la escena. No se ejecuta código generado por IA.
- **Aislamiento del proceso de Blender:**
  - entorno limpio (sin claves ni variables `DV_*`) y directorio temporal privado;
  - `--factory-startup` y `--disable-autoexec`;
  - límite de hilos, de tiempo y de tamaño de archivo.
- **Flujo de un plano:**
  1. Boceto de baja resolución, que además mide la velocidad real del servidor.
  2. Render Cycles con el progreso fotograma a fotograma en Live Studio.
  3. Codificación con FFmpeg.
  4. Guardado en la biblioteca del vídeo, el `.blend` y el `.glb`.
- **Preferencia frente a Runway:** se usa Blender cuando el plano es `render_3d`, o cuando es `generated_video` con `blender_equivalent=true`.
- **Configuración para 2 vCPU:**
  - `DV_MAX_HEAVY_RENDERS=1` y `DV_BLENDER_THREADS=2`;
  - render a 720p reescalado y 16 muestras con eliminación de ruido;
  - tope de 25 min por plano, medido con el boceto.
- **Worker GPU:** con el perfil `gpu`, `DV_BLENDER_DEVICE=GPU` y `DV_WORKER_JOB_TYPES=agent_task`. Los workers en otras máquinas necesitarían una base de datos compartida (Postgres), no SQLite.

## Credenciales: cómo se resuelven
1. Clave guardada en Ajustes, cifrada con la clave compartida (`DV_ENCRYPTION_KEY` o `/data/keys/encryption.key` en el volumen).
2. Variable de entorno de `.env` que Docker pasa a todos los contenedores (`env_file`). Se aceptan alias como `CLAUDE_API_KEY` o `RUNWAY_API_KEY`.

Los valores se limpian (espacios, comillas, saltos de línea de Windows o del móvil). Si una clave guardada no se puede descifrar, se indica en vez de tratarla como «sin configurar». **Ajustes → Ajustes avanzados → Diagnóstico** compara lo que ven la API y cada worker: clave de cifrado, base de datos y variables presentes, sin mostrar valores.
