# Cattr 4.5.0 en ARM64

Evidencias y detalles del piloto en Dokploy. Conserva la licencia SSPL 1.0 y los avisos de upstream. No compiles en el VPS. El fork público es `pabloluna3596afk/cattr-app`; la publicación desde GitHub y el despliegue real quedan a cargo del PM y del propietario.

## Construir y publicar

El workflow vive en `main` del fork y solo admite ejecución manual. La entrada `version` acepta un tag de upstream; vacía consulta exclusivamente `/repos/cattr-app/server-application/releases/latest`, no la rama principal ni el último tag sin release. Usa `ubuntu-24.04-arm` y construye `linux/arm64`. Publica:

- `ghcr.io/pabloluna3596afk/cattr:<version seleccionada>`
- `ghcr.io/pabloluna3596afk/cattr:sha-<7 caracteres>`
- `ghcr.io/pabloluna3596afk/cattr:stable`

El SHA corto identifica el commit del tag de upstream. La imagen lleva también el commit de los ajustes del fork como etiqueta `io.cattr.arm64.patch-revision`. El digest aparece en el log y el resumen. La publicación en GHCR queda sin verificar hasta ejecutar Actions en el fork. El paquete debe hacerse público una vez para permitir la descarga anónima desde Dokploy.

Actions conserva los archivos del fork y descarga el tag de `cattr-app/server-application` en otra carpeta. Aplica `patches/arm64/*.patch` en orden y falla con el nombre del parche si no encaja. Regenera URLs y checksums ARM64 con la versión de mise indicada por ese upstream, sin fijar versiones de Caddy/Pebble/supercronic desde el fork. Los archivos originales no quedan modificados en la rama. Si una versión cambia la estructura que requieren los ajustes, hay que adaptarlos antes de publicar; no se omiten errores ni se vuelve silenciosamente a otra versión.

El runner nativo está documentado en [GitHub](https://docs.github.com/en/actions/reference/runners/github-hosted-runners). Como alternativa en un runner amd64, cambia `runs-on` a `ubuntu-24.04`, instala QEMU antes del build y conserva `--platform linux/arm64`. En ese runner desechable:

```sh
docker run --privileged --rm --name cattr-binfmt --label created-by=claude-pm tonistiigi/binfmt --install arm64
```

En esta PC Docker Desktop ya anuncia emulación ARM64. El Dockerfile parcheado genera los archivos web en `$BUILDPLATFORM`, porque esos archivos no dependen de la CPU del servidor. PHP, Caddy, Pebble, supercronic y la imagen final usan ARM64. Ejemplo local en Linux/WSL con Docker y emulación ARM64, desde el fork y después de obtener los tags oficiales mediante `git fetch upstream --tags`:

```sh
version=v4.5.0
source_dir=$(mktemp -d -t cattr-arm64-XXXXXX)
git archive "$version" | tar -x -C "$source_dir"
bash deploy/arm64/apply-patches.sh "$source_dir"
bash deploy/arm64/lock-runtime.sh "$source_dir"
mise_image=$(awk '$1 == "FROM" && $2 ~ /^ghcr[.]io\/jdx\/mise:/ {print $2; exit}' "$source_dir/Dockerfile")
docker buildx build --platform linux/arm64 --build-arg "APP_VERSION=${version#v}" --build-arg "MISE_FRONTEND_IMAGE=$mise_image" --label created-by=claude-pm --tag cattr-arm64:smoke --load --progress plain "$source_dir"
docker image inspect --format '{{.Architecture}}' cattr-arm64:smoke
python deploy/arm64/smoke.py --image cattr-arm64:smoke --output cattr-smoke-result.json
```

El script necesita Python 3.10+ y Docker Compose v2; usa solo la biblioteca estándar. Genera credenciales temporales en memoria, puertos libres de loopback y un proyecto `cattr-smoke-*`. Selecciona una subred /24 libre dentro de `10.240.0.0/12`, sin solaparse con las redes Docker existentes; esto funciona incluso si se agotaron los pools automáticos. En esta PC se comprobaron también las rutas IPv4 del host antes de usar ese rango.

El override de humo desactiva AIO nativa de InnoDB, que no está disponible bajo esta emulación QEMU. El Compose de producción conserva el comportamiento nativo de MySQL. La prueba espera a que Octane escuche antes de enviar HTTP para no generar errores 502 artificiales durante el arranque.

Ejecuta migraciones y `InitialSeeder`, crea el administrador con `--o` para evitar registrar la instancia de prueba, arranca el modo `all` y verifica HTTP 8080, el handshake y el evento de Reverb 8081, Swoole, cinco servicios activos, contraseña/rol del admin, ausencia del admin por defecto y migraciones pendientes. Comprueba las cabeceras ELF AArch64 de PHP, Caddy, Pebble y supercronic, las extensiones PHP necesarias, UID 10000 y presencia de los assets web. Guarda JSON, logs con secretos ocultos y doce muestras de memoria. Finalmente elimina solo su proyecto y volúmenes, incluso ante un fallo. Una prueba de humo en reposo no demuestra capacidad con usuarios concurrentes.

## Dokploy y primer administrador

Usa `deploy/arm64/docker-compose.yml`. La imagen es exactamente `ghcr.io/pabloluna3596afk/cattr:${CATTR_VERSION:-v4.5.0}`. `.env.example` en esta carpeta es el ejemplo propio; el de la raíz queda intacto y sigue siendo el de upstream para construir el frontend. Introduce las variables del ejemplo propio en Dokploy. Los campos vacíos obligatorios impiden arrancar Compose. No pongas contraseñas en el repositorio ni uses las credenciales por defecto. `REQUEST_SIGNATURE` aparece en el ejemplo de upstream, pero no se encontró una referencia de uso en el código del servidor inspeccionado; se transmite por compatibilidad y su efecto queda **sin verificar**.

Genera `APP_KEY` con 32 bytes aleatorios y prefijo `base64:`. Por ejemplo, en una consola privada:

```sh
python -c "import base64,secrets; print('base64:'+base64.b64encode(secrets.token_bytes(32)).decode())"
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Usa valores distintos del segundo comando para `APP_ADMIN_PASSWORD`, `DB_PASSWORD`, `MYSQL_ROOT_PASSWORD`, `REQUEST_SIGNATURE` y `REVERB_APP_SECRET`. Completa también `APP_ADMIN_EMAIL`, `APP_ADMIN_NAME`, `DB_DATABASE` y `DB_USERNAME` (usuario de aplicación distinto de `root`). `APP_URL` y `FRONTEND_APP_URL` deben ser la misma URL pública HTTPS del piloto. Conserva la clave pública de Reverb `cattr`: está incorporada al frontend. `REVERB_APP_ID=app` y el secreto deben permanecer estables.

El entrypoint `all` ejecuta migraciones, seeder y creación del admin antes de los servicios (`init/container-entrypoint.sh:94`, `:102`, `:174`). Usa las variables de entorno del admin aunque Laravel tenga configuración cacheada (`app/Console/Commands/MakeAdmin.php:38`, `:79`, `:91`). En siguientes arranques, si ese correo existe, omite crearlo (`:46`); cambiar la variable no cambia la contraseña existente. No borres ni recrees volúmenes para cambiar contraseñas.

El primer aprovisionamiento automático intenta registrar correo del administrador, versión y módulos con el servidor estadístico de Cattr (`app/Console/Commands/MakeAdmin.php:54`; `app/Console/Commands/RegisterInstance.php:46`). Para omitir ese registro, antes del primer arranque de `all`, ejecuta en el entorno preparado:

```sh
docker compose -f deploy/arm64/docker-compose.yml up -d --wait cattr-db
docker compose -f deploy/arm64/docker-compose.yml run --rm --no-deps cattr migrate
docker compose -f deploy/arm64/docker-compose.yml run --rm --no-deps cattr exec php artisan cattr:make:admin --o --no-interaction
docker compose -f deploy/arm64/docker-compose.yml up -d cattr
```

La aplicación usa UID/GID 10000. Deja que Docker inicialice el volumen nuevo desde la imagen; los directorios de almacenamiento deben seguir siendo escribibles por ese usuario. Los volúmenes lógicos son `cattr_storage` y `cattr_db`; Compose antepone el nombre de proyecto para evitar colisiones. No publiques MySQL ni Octane 8090.

## Dominio y Reverb en Traefik

En Dokploy conecta Traefik a la red de `cattr` y configura HTTPS. Crea dos routers sobre el mismo dominio: web con destino HTTP `cattr:8080`; websocket con regla `Host(<dominio>) && PathPrefix(/app/)`, prioridad superior y destino HTTP `cattr:8081`. Traefik debe conservar el upgrade websocket. El navegador utiliza `wss://<dominio>/app/cattr`; no debes publicar el puerto 8081 directamente en el host. El backend publica eventos contra `127.0.0.1:8081` por HTTP; son ajustes distintos de la URL pública. Caddy también puede reenviar upgrades `/app/*` desde 8080 (`runtime/caddy/Caddyfile:53`, `:67`). Elige una sola ruta efectiva para esas conexiones.

La conexión real con el Traefik del VPS queda **sin verificar**, porque este trabajo no toca el VPS ni sus paneles.

## Memoria y piloto

Por decisión posterior del propietario, el techo se amplía a 2.560 MiB (2,5 GiB): 2.048 MiB para Cattr y 512 MiB para MySQL, sin swap adicional. Los intentos con límites menores bajo QEMU causaron OOM; no se consideran aprobados. Son techos con margen, no una afirmación de consumo real. Las medidas anteriores mostraron un pico de unos 452 MiB en MySQL antes de reducir sus reservas y muertes internas de Cattr incluso con 1.152 MiB; por eso se abandona el presupuesto original de 1,5 GiB.

MySQL conserva un buffer pool de 64 MiB, hasta 20 conexiones y cachés de tablas limitadas; Performance Schema y el protocolo X están desactivados. Cattr utiliza un worker HTTP y un task worker de Octane y hasta dos CPU. La prueba registra doce muestras en reposo y los picos de cgroup, revisa OOM y reinicios y conserva los valores reales en JSON. El workflow ejecuta esta prueba en ARM64 nativo antes de publicar, muestra las medidas en el resumen y guarda el archivo `cattr-arm64-smoke`. Ese resultado debe usarse para revisar los límites del piloto; la prueba QEMU no demuestra el consumo del VPS nativo. Mientras no se ejecute Actions, la medición nativa queda **sin verificar**.

La comprobación de administrador y migraciones se hace antes de arrancar todos los servicios, evitando añadir otro proceso PHP completo al pico de arranque durante la medición. Después se comprueba también el login por API. Los workers se controlan mediante entorno (`config/octane.php:51`). El presupuesto cubre estos dos servicios; Traefik, Dokploy y el sistema consumen memoria aparte. El volumen de capturas necesita una política de retención y espacio disponible.

Después de publicar y antes de ampliar el piloto:

1. Verifica arquitectura y digest de la imagen descargada. Arranca con almacenamiento nuevo y credenciales propias; confirma login del admin.
2. Crea un usuario normal, proyecto y tarea. Conecta un cliente de escritorio a la URL HTTPS y registra una sesión corta. Confirma tiempo, capturas y actualizaciones Reverb.
3. Prueba pausa, salida, desconexión y sincronización posterior. Intenta mover y borrar un intervalo propio. Comprueba que no accede a intervalos ajenos.
4. Mide `docker stats` con las capturas y concurrencia esperadas. Comprueba OOM, reinicios y logs; el límite de memoria no garantiza que toda carga quepa.
5. Respalda y restaura ambos volúmenes antes de usar datos reales. Conserva también `APP_KEY` y los secretos de la instancia fuera del repositorio.

## Qué permite un usuario normal

Verificado por lectura del servidor en `v4.5.0`; las rutas indicadas son relativas a la raíz. Estas reglas no se han ensayado con un cliente de escritorio instalado en este trabajo.

| Acción | Resultado y evidencia |
| --- | --- |
| Pausar o detener el registro | El servidor recibe intervalos con inicio y fin; no contiene un control que obligue al proceso del escritorio a seguir ejecutándose (`app/Http/Requests/Interval/CreateTimeIntervalRequest.php:38`). En el cliente oficial, el menú **Stop current task** llama a `tracker.stop()` y existe **Quit**. La revisión de escritorio inspeccionada se enlaza debajo. |
| Cerrar la ventana o salir de la app | **Quit** existe en el menú del escritorio. El efecto de cerrar solo la ventana (ocultar o terminar), las políticas de cada sistema operativo y su funcionamiento instalado quedan **sin verificar**. Cerrar la página web no demuestra que se haya detenido el cliente. |
| Editar intervalos propios | La policy permite `update` al propietario (`app/Policies/TimeIntervalPolicy.php:68`). La edición expuesta en esta versión reasigna la tarea, no modifica libremente inicio/fin: `app/Http/Requests/Interval/BulkEditTimeIntervalRequest.php:26`, `:53`; `app/Http/Controllers/Api/IntervalController.php:160`. La tarea destino se vuelve a autorizar. |
| Borrar intervalos propios | Permitido por `destroy` y `bulkDestroy` (`app/Policies/TimeIntervalPolicy.php:91`, `:103`). Hay botón y petición de borrado en `resources/frontend/core/modules/Dashboard/components/TimeIntervalEdit.vue:24`, `:129`. No se encontró una opción de entorno para impedir al propietario borrar sus intervalos. |
| Introducir tiempo manual | Depende de `manual_time` y de pertenencia/asignación al proyecto/tarea (`app/Policies/TimeIntervalPolicy.php:27`). Un usuario no puede cambiar por sí mismo ese permiso (`app/Policies/UserPolicy.php:14`, `:56`). |
| Capturas obligatorias | `SCREENSHOTS_STATE=required` prevalece sobre empresa/proyecto/usuario (`app/Enums/ScreenshotsState.php:57`; `app/Models/Project.php:191`; `app/Models/User.php:304`). Un usuario no puede desactivar la obligación heredada. El servidor acepta crear un intervalo sin adjunto porque `screenshot` es `sometimes|required|image` (`app/Http/Requests/Interval/CreateTimeIntervalRequest.php:55`); la política no prueba que siempre haya una captura ni impide detener el cliente. |
| Roles | Admin=0, Manager=1, User=2, Auditor=3 (`app/Enums/Role.php:9`). Admin obtiene autorización previa en las policies; manager puede administrar proyectos y auditor tiene lectura amplia de intervalos (`app/Policies/ProjectPolicy.php:15`, `:30`; `app/Scopes/TimeIntervalAccessScope.php:30`). El usuario normal ve principalmente sus intervalos, con ampliaciones según rol de proyecto (`:35`). No puede crear/eliminar usuarios ni ascenderse (`app/Policies/UserPolicy.php:46`, `:54`, `:71`). No se ha hecho una auditoría exhaustiva de todos los endpoints. |

La app de escritorio existe para registrar tiempo y actividad: [descargas oficiales](https://cattr.app/desktop/) y [código fuente](https://github.com/cattr-app/desktop-application). La página de descargas se consultó el 16 de diciembre de 2026; no se instalaron ni validaron sus paquetes. Evidencia de pausa y salida en la revisión `be2ca7db04c746b178c8096da996c6596dff23dd`: [menú, líneas 74–98](https://github.com/cattr-app/desktop-application/blob/be2ca7db04c746b178c8096da996c6596dff23dd/app/src/components/tray.js#L74), [control de pausa, línea 174](https://github.com/cattr-app/desktop-application/blob/be2ca7db04c746b178c8096da996c6596dff23dd/app/renderer/js/components/user/tasks/Tracker.vue#L174). Esa revisión es independiente del tag del servidor; compatibilidad del cliente descargado con este servidor: **sin verificar**.

## Seguir upstream

`patches/arm64/` contiene las diferencias de los archivos originales modificados. Para una actualización, parte de una copia limpia del tag destino, ejecuta `git apply --check` y revisa cada parche antes de aplicarlo. Los archivos nuevos de despliegue, workflow y prueba se mantienen aparte del código de aplicación. Conserva las versiones bloqueadas y regenera el lockfile con las dos plataformas si cambias herramientas; no desactives `--locked` para ocultar un fallo.
