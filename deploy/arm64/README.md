# Cattr en ARM64

## Sacar una version nueva

Antes de actualizar, guarda un respaldo de la base, los archivos de Cattr y sus claves. Anota la versión que está funcionando.

Sincroniza `main` del [fork](https://github.com/pabloluna3596afk/cattr-app) con el repositorio original usando **Sync fork → Update branch**. En **Actions → Publish ARM64 → Run workflow**, elige `main`. Deja `version` vacía para usar el último release publicado o escribe una versión, como `v4.5.0`. No hay ejecuciones automáticas ni programadas. Espera a que termine correctamente y anota la versión que muestra.

En Dokploy, cambia solo `CATTR_VERSION` a esa versión y vuelve a desplegar. Para volver atrás, recupera la versión anterior **y el respaldo compatible de la base y los archivos**; cambiar la imagen por sí solo no deshace los cambios de la base. Si la construcción falla, conserva la versión que funciona.

## Primer despliegue

El PM debe incorporar estos archivos a `main` del fork. En Actions, desactiva los demás flujos heredados y deja habilitado **Publish ARM64**; ejecútalo una vez. Después, abre el paquete `cattr` en GitHub y cambia su visibilidad a **Public**; esto se hace una sola vez para que Dokploy pueda descargarlo sin contraseña.

En Dokploy usa [docker-compose.yml](docker-compose.yml) de esta carpeta y completa las variables de [.env.example](.env.example), incluyendo `CATTR_VERSION=v4.5.0`, tu correo y una contraseña propia para el primer administrador. Genera las claves como explica [VERIFICACION.md](VERIFICACION.md); conserva una copia privada. Configura el dominio HTTPS hacia el puerto 8080 y las conexiones `/app/` hacia el 8081. No publiques MySQL ni el puerto 8090. El primer arranque prepara la base y crea el administrador.

Comprueba que puedes entrar y registrar una sesión corta con la [app de escritorio](https://cattr.app/desktop/). La app puede pausarse y el usuario puede borrar intervalos propios: los detalles, límites de memoria y pruebas están en [VERIFICACION.md](VERIFICACION.md). El código de upstream queda intacto en `main`; los ajustes se aplican únicamente a la copia usada para construir cada imagen. Se conserva la licencia SSPL 1.0.
