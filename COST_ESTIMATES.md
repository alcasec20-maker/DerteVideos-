# Estimaciones de coste

> Todos los precios son **supuestos de planificación**. Se configuran con `DV_PRICE_TABLE_JSON` y deben contrastarse con las tarifas vigentes de cada proveedor antes de cobrar a nadie.

## Supuestos por defecto (`planner/costs.py`)

| Concepto | USD |
|---|---|
| LLM, entrada (por millón de tokens) | 3.00 |
| LLM, salida (por millón de tokens) | 15.00 |
| TTS (por 1000 caracteres) | 0.015 |
| vCPU-hora (workers de render) | 0.045 |
| GPU-hora | 0.80 |
| Almacenamiento (GB-mes) | 0.023 |
| Egress (GB) | 0.09 |

Factor de render con x264 `veryfast`: vCPU-segundos por segundo de vídeo.

| 720p | 1080p | 4K |
|---|---|---|
| 2 | 4 | 16 |

Se multiplica por 2 a 60 fps. El coste **real** se registra a partir del tiempo de pared × vCPU de cada render y sirve para recalibrar estos factores.

## Coste por vídeo (ejemplos con los supuestos)

| Caso | Render | LLM | TTS | Almacenamiento y egress | Total aprox. |
|---|---|---|---|---|---|
| TikTok 60 s 1080p, 1 versión | $0.003 | $0.065 | $0.014 | $0.007 | **~$0.09** |
| Igual, en 4K | $0.012 | $0.065 | $0.014 | $0.029 | **~$0.12** |
| YouTube 10 min 1080p + 3 shorts | $0.04 | $0.10 | $0.14 | $0.07 | **~$0.35** |
| + 5 escenas de vídeo IA de 5 s (Fase 3) | — | — | — | — | **+$1–5** según el proveedor |

En conclusión, el render con CPU es barato. Lo que encarece cada vídeo son la **generación de vídeo IA**, el **TTS premium** y las **licencias de stock**. Por eso la guardia de presupuesto se aplica antes de cada trabajo y el decisor de origen de escena (Fase 3) solo debe recurrir a la generación cuando aporte valor.

## Infraestructura mensual (orientativa)

| Etapa | Componentes | USD/mes |
|---|---|---|
| Piloto (1–20 usuarios) | 1 VM de 4 vCPU (API + worker), Postgres pequeño, 200 GB en S3/R2 | 40–80 |
| Lanzamiento (≈500 usuarios) | 2 réplicas de API, 3–10 workers CPU autoescalados, Postgres gestionado, 2 TB de almacenamiento, CDN | 400–1200 |
| Escala (miles) | Más un pool GPU bajo demanda (escala a cero), Redis o BullMQ, observabilidad | 3000+ (dominado por GPU y egress) |

Recomendación: usar Cloudflare R2 o un almacenamiento sin coste de egress para los entregables, porque las descargas de vídeo dominan el egress.

## Modos de calidad

| Modo | CRF | Uso |
|---|---|---|
| Económico | 24 | borradores y pruebas |
| Equilibrado | 21 | por defecto |
| Profesional | 18 | entregables |
| Máxima | 16 | archivo y masters |

En la Fase 3 el modo elegido también decidirá qué proveedor de generación se usa.
