# Seguridad

## Implementado (Fase 1)

| Control | Detalle |
|---|---|
| Contraseñas | scrypt con N=2^17, r=8, p=1 y sal de 16 bytes. Mínimo de 10 caracteres. Comparación en tiempo constante |
| Sesión | JWT HS256 con expiración (12 h por defecto) en una cookie `HttpOnly`, `SameSite=Strict` y `Secure` en producción. Se acepta `Bearer` para clientes de API |
| CSRF | Toda petición mutante autenticada por cookie exige la cabecera `X-DV-CSRF: 1`, que un formulario de otro sitio no puede añadir |
| Rate limiting | 10 intentos por minuto y por IP en registro y login (en memoria; en producción pasará a Redis o al balanceador) |
| Autorización | Todas las rutas de proyecto, asset y trabajo comprueban el propietario; las ajenas devuelven 404, no 403 |
| Cabeceras | CSP `default-src 'self'` (sin scripts inline), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy` |
| CSP de estilos | Se permite `'unsafe-inline'` solo en `style-src` porque la UI usa atributos `style`. Los scripts siguen limitados a `'self'` |
| XSS | La UI escapa todo texto dinámico (`esc()`) antes de insertarlo en el DOM |
| Subidas | Streaming con límite de tamaño, nombres saneados y claves de almacenamiento validadas contra path traversal. El tipo real se determina con ffprobe, nunca por la extensión |
| Ejecución de procesos | FFmpeg se invoca con listas de argumentos (sin shell). Los subtítulos van en archivos, no interpolados en el grafo de filtros |
| Secretos de terceros | Tabla `provider_credentials` cifrada con Fernet (`DV_ENCRYPTION_KEY`). **Nunca se guardan contraseñas** de Envato, YouTube, TikTok o Instagram: solo tokens OAuth |
| Configuración | Secretos solo por variables de entorno. En producción la app no arranca sin `DV_SECRET_KEY` y `DV_ENCRYPTION_KEY`. `.env` está en `.gitignore` |
| Auditoría | `audit_log`: registro, logins correctos y fallidos, creación y borrado, subidas, comandos IA |
| Borrado de datos | `DELETE /api/account` borra los proyectos y los archivos y anonimiza al usuario |
| Presupuesto | Ningún trabajo con coste supera el presupuesto del proyecto (protección contra facturas descontroladas) |

## Pendiente antes de producción

- Rotación de claves JWT (`kid`) y revocación de sesiones (tabla de sesiones o denylist).
- MFA (TOTP o passkeys).
- Rate limiting distribuido y también en `/command` (coste de LLM).
- Escaneo antivirus de las subidas y límites de duración y resolución por plan.
- Workers sin red de salida salvo hacia los proveedores permitidos, con FFmpeg en un sandbox (seccomp/gVisor), porque los demuxers procesan entradas no confiables.
- Almacenamiento en S3 con cifrado en reposo y URLs firmadas de corta duración.
- Refresh y revocación de los tokens OAuth de redes y pantalla de conexiones (Fase 5).
- Política de retención de datos y exportación RGPD.
- Pentest externo.

## Reporte de vulnerabilidades
Correo de seguridad por definir. No abrir issues públicos con detalles explotables.
