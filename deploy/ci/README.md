# Despliegue automático: staging automático, producción con tu aprobación

## Instalación (una sola vez)
1. En la consola de DigitalOcean, como root, ejecuta:
   ```
   curl -fsSL https://raw.githubusercontent.com/alcasec20-maker/dertevideos-/main/deploy/install.sh | bash
   ```
2. En GitHub (repositorio → Settings → Secrets and variables → Actions → New repository secret), crea los 4 secretos que muestra el script:

| Secreto | Valor |
|---|---|
| `DEPLOY_HOST` | `159.89.136.165` |
| `DEPLOY_USER` | `dvdeploy` |
| `DEPLOY_KNOWN_HOSTS` | la línea de la huella del servidor que muestra el script |
| `DEPLOY_SSH_KEY_B64` | la línea larga de la clave privada que muestra el script (solo se muestra una vez) |

## Después de instalar (todo desde la app de GitHub)
- **Push a `main`:** se ejecutan los tests (incluido un render real de Blender) y la imagen de producción. Después se despliega automáticamente en staging, se verifica y aparece en la URL de pruebas.
- **Actions → «Aprobar producción» → Run workflow:** publica en producción el último commit que pasó staging (o el que indiques). El despliegue:
  1. drena los workers;
  2. hace una copia de la base de datos;
  3. comprueba la salud;
  4. hace rollback automático si algo falla;
  5. verifica los proveedores;
  6. confirma desde Internet que `/healthz` informa ese commit.
- **Actions → «Operaciones»:** permite `status`, `verify` (comprobación real de proveedores), `diag` (claves, base de datos, variables, disco y memoria), `logs` (api, worker o caddy, con las claves ocultas) y `rollback`, en staging o en producción.

## Seguridad
- La clave de GitHub solo puede ejecutar las órdenes de la lista blanca (`deploy`, `staging`, `rollback`, `status`, `verify`, `diag`, `logs`). Lo garantizan un forced command y una única regla sudo. No permite shell ni redirección de puertos.
- Solo se despliegan commits que existen en `origin/main` o en `origin/staging`.
- `.env`, las claves de cifrado, los volúmenes y los certificados nunca se reescriben.
- Staging está aislado: tiene su propia base de datos, sus propias claves y su propio `.env.staging`, y va protegido con contraseña.
