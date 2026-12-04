# Integraciones externas

Regla general: una integración solo aparece como disponible en `/api/system/capabilities` cuando sus credenciales están configuradas, y ningún adaptador devuelve resultados simulados. Las condiciones de cada proveedor cambian, así que **deben revisarse en su documentación oficial antes de cada lanzamiento**. Este documento recoge el estado conocido en el momento de escribirlo.

## Implementadas

### Anthropic (Claude), planificador creativo 🟡
- Endpoint: `POST https://api.anthropic.com/v1/messages`, cabeceras `x-api-key` y `anthropic-version: 2023-06-01`.
- Modelo configurable con `DV_CLAUDE_MODEL` (por defecto `claude-sonnet-5-5`).
- Salida: un JSON con gancho, guion, storyboard (con el origen de cada escena), música, transiciones, color, miniatura, metadatos y `research_notes` (afirmaciones que deben verificarse antes de publicar).
- Coste: se aplica la guardia de presupuesto antes de la llamada y se registra el coste real a partir de `usage`.
- Si falla, se usa el plan por reglas y el blueprint muestra `llm_error`.
- **Pendiente:** prueba en vivo y uso de *structured outputs / tool use* para garantizar el esquema JSON.

### OpenAI TTS 🟡
- Endpoint: `POST https://api.openai.com/v1/audio/speech`. Modelo por defecto `gpt-4o-mini-tts`, salida WAV.
- Límite de 4000 caracteres por llamada; los guiones largos deben dividirse por escenas.
- **Pendiente:** prueba en vivo, botón en la UI y otros proveedores como ElevenLabs (mejores voces de español de España).

### FFmpeg ✅
- Necesita libx264, libass y libfreetype. La ruta NVENC requiere drivers NVIDIA en el worker.

## Planificadas

### Envato (Fase 4), con limitaciones importantes
- **Envato Market** (ThemeForest, VideoHive…): la API oficial (`api.envato.com`) con OAuth permite listar las *compras* del usuario y obtener la URL de descarga de los artículos que ha comprado. Es viable para material comprado en VideoHive o AudioJungle.
- **Envato Elements** (suscripción): no hay, que sepamos, una API pública de búsqueda y descarga para terceros. Las licencias de Elements se registran por proyecto en la propia web de Elements. **No se automatizará la descarga mediante scraping ni sesiones del navegador**: eso vulneraría los términos y la regla del prompt.
- Alternativa honesta para Elements: el usuario descarga el archivo y lo sube a DerteVideos, indicando el código de licencia, que queda en el registro de licencias con el proveedor `envato_elements`. Si Envato publica una API para socios, se añadirá un adaptador.

### Pexels / Pixabay (Fase 4)
- APIs gratuitas con clave, búsqueda de vídeo e imagen y descarga directa permitida. Tienen límites de peticiones por hora.
- Se guardarán atribución y URL de origen en `asset_licenses`.

### Shutterstock / Storyblocks
- Requieren contrato o plan de API comercial. Se integrarán solo si el usuario aporta un acuerdo.

### YouTube Data API v3 (Fase 5)
- OAuth 2.0 con el scope `youtube.upload` y subida reanudable.
- Cuota diaria por proyecto de Google Cloud; una subida consume mucha cuota.
- Programación con `status.publishAt` (requiere `privacyStatus=private`). Las miniaturas personalizadas requieren canal verificado.
- Las apps sin verificar suben los vídeos como privados hasta que se supera la auditoría de Google.

### TikTok Content Posting API (Fase 5)
- OAuth con los scopes `video.upload` / `video.publish`.
- Hasta que la app supera la auditoría de TikTok, el contenido publicado queda en privado.
- Opción «subir como borrador» para que el usuario termine en la app.

### Instagram / Facebook, Graph API (Fase 5)
- Requiere cuenta profesional de Instagram vinculada a una página de Facebook y revisión de la app por Meta (`instagram_content_publish`).
- Publicación de Reels por contenedor en dos pasos y límite de publicaciones por cuenta cada 24 h.

### Generación de imagen y vídeo IA (Fase 3)
- Cada adaptador declara: precio por segundo o por imagen, duración máxima, resolución y si permite uso comercial.
- Solo se conectarán proveedores con API pública y documentada en el momento de la integración. **Nunca se fingirá un modelo inexistente.**

### ASR (Fase 2)
- Opciones: Whisper autoalojado en GPU (faster-whisper large-v3) o APIs como Deepgram, AssemblyAI y OpenAI.
- Se necesitan timestamps por palabra.

## Límites de plataforma usados en el control de calidad
Los valores están en `media/qc.py` (`PLATFORM_LIMITS`): TikTok 600 s, YouTube Shorts 180 s, Instagram Reels 180 s. **Revisar** con la documentación oficial antes de cada lanzamiento, porque estos límites cambian con frecuencia.
