# Deuda técnica

| # | Deuda | Impacto | Plan |
|---|---|---|---|
| 1 | Starlette directo en lugar de FastAPI (sin OpenAPI automática) | Documentación de API manual | Migrar los handlers a FastAPI con modelos Pydantic de petición y respuesta |
| 2 | SPA vanilla | El editor no escala a drag & drop ni waveforms | Next.js + TypeScript en la Fase 2 |
| 3 | SQLite | Un solo nodo de escritura | Adaptador Postgres (psycopg) detrás de `Database`; el SQL ya es compatible salvo `RETURNING` y `BEGIN IMMEDIATE` |
| 4 | Almacenamiento local | No sirve con varios nodos | Driver S3 (boto3) y subida directa con URL firmada |
| 5 | Rate limiter en memoria | Se reinicia y no se comparte entre réplicas | Redis o el balanceador |
| 6 | Planificador Claude y TTS de OpenAI sin prueba en vivo | Riesgo de errores de integración | Test de contrato con clave real en CI (job manual) |
| 7 | Timing de subtítulos proporcional al texto | Desincronía con la voz real | ASR con timestamps por palabra (Fase 2) |
| 8 | Las versiones por plataforma solo cambian el encuadre (cover crop) | Puede cortar sujetos en 9:16 | Reencuadre con seguimiento de caras (Fase 2) y re-edición por plataforma (Fase 6) |
| 9 | Factores de coste de CPU fijos | Estimación imprecisa | Recalibrar con `cost_entries` reales |
| 10 | El JWT no se puede revocar antes de que caduque | Riesgo si se roba la cookie | Tabla de sesiones |
| 11 | La reproducción del timeline completo exige renderizar | Ciclo de iteración lento | Render de previsualización a 540p rápido y luego WebCodecs |
| 12 | La UI no tiene botón de TTS | La voz IA solo es accesible por API interna | Añadir con el estudio de voz |
