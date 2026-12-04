# Derte Intelligence

Derte Intelligence analiza el mercado de cada idea de documental antes de invertir dinero en producirla.

## Flujo obligatorio
1. Introduces la idea en **Crear**.
2. **Derte Intelligence** investiga el mercado: competencia, demanda, documentales similares, tu canal…
3. El motor predictivo calcula las curvas de visualizaciones pesimista, intermedia y optimista (24 h → 365 días).
4. Se calculan el informe económico (costes por API, reutilización, coste por cada 1.000 visualizaciones, punto de equilibrio y retorno) y el **DerteScore**.
5. Se presentan alternativas y una estrategia: 5 títulos, 3 miniaturas, descripción, palabras clave, estructura, gancho de 30 s, retención, Shorts y publicación.
6. **Tú decides**: aprobar (y elegir título), modificar (se reanaliza) o rechazar (no se gasta nada en producción audiovisual).
7. Siguen la dirección artística con bocetos y tu aprobación del estilo, y después la producción autónoma, el control de calidad y la exportación.
8. Al publicar, vinculas el enlace de YouTube en la ficha del documental. DerteVideos lee sus resultados reales a las 24 h, 48 h y 7, 15, 30, 60, 90, 180 y 365 días, y los compara con la previsión.
9. Con al menos 5 resultados reales en un horizonte se activa la calibración estadística. Antes de eso **no se simula aprendizaje**.

El análisis se ejecuta en el servidor aunque cierres Safari o bloquees el iPhone. Tiene su propio límite de presupuesto (por defecto 1 € por análisis, editable).

## Fuentes de datos
| Fuente | Uso | Requisito |
|---|---|---|
| YouTube Data API v3 | Competencia, comparables (visualizaciones, antigüedad, suscriptores), tu canal y el seguimiento de los vídeos publicados | `YOUTUBE_API_KEY` |
| Wikimedia Pageviews | Interés público histórico, tendencia y estacionalidad | Ninguno |
| YouTube Analytics API v2 | Retención, duración media, tiempo de reproducción, suscriptores, fuentes de tráfico e ingresos de **tus** vídeos | OAuth (opcional) |
| Google Trends | No se usa | Google no ofrece una API pública general y no se hace scraping. Se indica en cada informe. |

Las impresiones y el CTR de miniaturas **no están disponibles en la API de YouTube**; la interfaz lo indica.
Si una fuente falla o no está configurada, el informe lo dice, baja la confianza y nunca rellena el hueco con cifras inventadas.
Con menos de 5 vídeos comparables del tamaño de tu canal no se genera una predicción numérica.

## Metodología de la predicción
- Las visualizaciones de cada vídeo comparable se normalizan a 365 días con un perfil de acumulación S(t). Es una hipótesis declarada que la calibración corrige.
- Con un **canal nuevo** solo se usan canales pequeños (menos de 10.000 suscriptores). Nunca se extrapola desde grandes creadores.
- Con un **canal consolidado** se usan canales de ×0,2 a ×5 tus suscriptores, escalados por visualizaciones por suscriptor, y se combinan con tus propios vídeos si indicas el ID del canal.
- Los escenarios corresponden a los percentiles 25, 50 y 75.
- Cada informe incluye la metodología, las fuentes, las hipótesis, la fecha y el nivel de incertidumbre con sus motivos.

## DerteScore (0–100)
Es un índice de oportunidad ponderado, **no una probabilidad de éxito**. Combina diez componentes y cada uno indica si procede de datos, de una estimación o de una valoración de la IA:
- Demanda
- Competencia
- Posicionamiento
- Originalidad
- Retención
- Monetización
- Atractivo comercial
- Diferenciación
- Coste
- Reutilización

Los pesos y su justificación se editan en **Inteligencia → Pesos del DerteScore y RPM**. Los RPM por idioma son supuestos editables.

La recomendación depende de la puntuación:

| Puntuación | Recomendación |
|---|---|
| 80 o más | Altamente recomendable |
| 65–79 | Recomendable |
| 50–64 | Viable con modificaciones |
| 35–49 | Riesgo elevado |
| Menos de 35 | No recomendable |

## Configuración de credenciales
### YouTube Data API (necesaria para la competencia y el seguimiento)
1. Abre [console.cloud.google.com](https://console.cloud.google.com) y crea un proyecto llamado «DerteVideos».
2. Ve a **APIs y servicios → Biblioteca**, busca **YouTube Data API v3** y pulsa **Habilitar**.
3. En **Credenciales → Crear credenciales → Clave de API**, restringe la clave a «YouTube Data API v3».
4. Añádela en el servidor: `echo 'YOUTUBE_API_KEY=…' >> /ruta/de/la/app/.env`. También puedes guardarla desde **Ajustes → Proveedores → YouTube Data API**, donde se cifra.

La cuota gratuita es de 10.000 unidades al día. Un análisis gasta unas 300–400 y queda en caché 24 h. `DV_YOUTUBE_DAILY_QUOTA` fija un tope propio.

### YouTube Analytics (opcional, para aprender de tu canal)
1. En el mismo proyecto, habilita **YouTube Analytics API**.
2. Configura la **Pantalla de consentimiento de OAuth** como tipo «Externo» y añade tu correo como usuario de prueba.
3. Crea las credenciales: **Credenciales → ID de cliente de OAuth → Aplicación web**, con este URI de redirección: `https://videos.derteapp.com/api/youtube/callback`.
4. Añade a `.env`: `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` y `GOOGLE_OAUTH_REDIRECT_URI`.
5. En **Inteligencia → Conectar**, autoriza el acceso de solo lectura. El token se guarda cifrado.

Los permisos pedidos son `youtube.readonly` y `yt-analytics.readonly`. `yt-analytics-monetary.readonly` solo se pide si marcas el canal como monetizado.

## Variables de entorno
`YOUTUBE_API_KEY`, `DV_YOUTUBE_DAILY_QUOTA`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` (ver `.env.example`).

## Tablas nuevas (migración 005, solo añade tablas)
`intel_settings`, `market_analyses`, `market_cache`, `api_quota`, `predictions`, `published_videos`, `video_outcomes`, `oauth_states`.
