# Despliegue continuo (GitHub Actions → DigitalOcean)

Cada `push` a `main` ejecuta los tests y, si pasan, despliega en `videos.derteapp.com`.

## Qué hace cada despliegue
1. Descarga el commit y reaplica las correcciones propias del servidor (`/etc/dertevideos/local.patch`).
2. Construye las imágenes mientras la versión actual sigue funcionando.
3. Hace una copia online de la base de datos en el volumen (`/data/backups`, conserva 10).
4. Drena los workers: cada uno termina su trabajo actual (hasta 2 h) y la cola sigue en la base de datos.
5. Arranca solo `api` y los workers. Caddy, los volúmenes y los certificados no se tocan.
6. Hace comprobaciones de salud (contenedor, `https://videos.derteapp.com/healthz` y workers estables).
   Si fallan, hace rollback automático al commit y a las imágenes anteriores.
7. Comprueba que `.env` no ha cambiado.

Nunca hay dos despliegues a la vez: lo impide la concurrencia de GitHub y un `flock` en el servidor.
El despliegue sigue en el servidor aunque se corte la conexión con GitHub.

## Configuración inicial (una sola vez)
Ejecuta como root en el servidor:
```
curl -fsSL https://raw.githubusercontent.com/alcasec20-maker/dertevideos-/main/deploy/ci/setup-server.sh -o /root/dv-setup.sh
bash /root/dv-setup.sh
```
Después crea en GitHub los 4 secretos que imprime el script: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_KNOWN_HOSTS` y `DEPLOY_SSH_KEY_B64`.

## Comandos útiles en el servidor
- `sudo dertevideos-deploy status`: muestra el commit desplegado y el último log.
- `ls /var/log/dertevideos-deploy/`: guarda el historial de despliegues (últimos 30).
- Despliegue manual: en GitHub, Actions → Deploy → Run workflow (opción «forzar»).
- Restaurar la base de datos (manual):
  1. `docker compose stop api worker`
  2. Copia `/data/backups/pre-deploy-….sqlite3` sobre `/data/dertevideos.sqlite3` dentro del volumen.
  3. `up -d`

## Seguridad
- La clave de GitHub solo puede ejecutar `deploy <sha>` o `status`. Lo garantizan un forced command y una única regla sudo.
- El usuario `dvdeploy` no tiene contraseña ni pertenece al grupo docker.
- Solo se despliegan commits que ya están en `origin/main`.
