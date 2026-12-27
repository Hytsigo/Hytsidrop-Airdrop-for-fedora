# Desarrollo y recuperación de Hytsidrop

La primera publicación completa de `main` conserva el estado del 26 de diciembre de 2026. El commit anterior, `ba419b3`, solo contiene el README original y el icono. Para localizar la primera versión con los dos programas de Rust en cualquier clon con historia completa, ejecuta desde la raíz del proyecto

```bash
base=$(git log --reverse --diff-filter=A --format=%H main -- Cargo.lock | head -n 1)
git show --stat --oneline "$base"
```

## Trabajar por ramas

Mantén en `main` una versión que permita enviar y recibir. Separa cambios de transmisión, recepción y controlador. El siguiente ejemplo crea una rama local para una sola hipótesis. Comprueba primero que `git status` esté limpio o guarda el trabajo pendiente en su rama.

```bash
git status --short --branch
git switch main
git pull --ff-only origin main
git switch -c experimento/tx-agregacion
```

Antes de integrar, revisa `git diff main...HEAD` para los commits de la rama, `git diff` para los cambios sin preparar y `git diff --cached` para el próximo commit. Añade rutas concretas. Excluye capturas, registros sin revisar, credenciales, direcciones de dispositivos y archivos recibidos.

Documenta cada ensayo con el commit, kernel, adaptador, perfil, sentido, bytes originales, duración y resultado final. Alterna control y variante con el mismo archivo y posición. Un cambio de perfil junto con un cambio de binario dificulta atribuir el resultado. Antes de adoptar una variante, repite la medición y comprueba el sentido inverso.

## Comprobaciones sin instalar

Desde la raíz, con Rust, Cargo, Python y las herramientas de Fedora indicadas en el [README](../README.md), ejecuta

```bash
cargo build --locked --release
cargo test --locked --workspace
PYTHONPATH=desktop python3 -B -m unittest discover -s desktop
PYTHONPATH=.:tools python3 -B -m unittest discover -s tools
for prueba in tools/test_*.sh; do bash "$prueba" || exit 1; done
git diff --check
git diff --cached --check
```

Cargo admite `--offline` si las dependencias ya están en caché. Algunos tests de herramientas requieren fuentes de módulos compilados en `target/diagnostico`. Se omiten cuando falta ese entorno. Las pruebas de shell simulan operaciones de servicio. Para ejercitar pares en una red virtual aislada usa `bash tools/bench_filin_queue.sh --pairs`. Requiere espacios de nombres de usuario y red y `tc`. No mide la velocidad de AirDrop.

Para probar recepción por bloques y archivos grandes con espacio disponible

```bash
HYTSIDROP_STREAM=1 cargo test --locked -p luftlift-rs chunked_upload_completes_on_cpio_trailer_without_http_zero_chunk
cargo test --locked -p luftlift-rs stream::tests::large_upload -- --ignored
TMPDIR="$PWD/target" cargo test --locked -p luftlift-rs afio_video_15gb -- --ignored
```

Las dos últimas pruebas escriben unos 600 MiB y 15 GB temporales respectivamente. Son opcionales.

## Configuración de la versión 0.2.0

Para equipos con los módulos preparados y el teléfono vinculado, consulta el [perfil USB bidireccional](usb-bidireccional.md). La sección siguiente documenta la versión anterior. No combines los ensayos temporales con la sesión bidireccional.

## Qué estaba instalado al crear la base

El equipo de referencia usaba Fedora 43 con kernel `7.3.4-100.fc43.x86_64`, RTL8821CU USB en 149/HT40+, `mon0` con MTU 3900 y la conexión habitual por `wlo1`. La interfaz se abría manualmente. El adaptador interno permanecía disponible para Internet.

El perfil rápido usa su propia copia de `filin` en `/usr/local/libexec/hytsidrop/usb-rapido/`. El servicio de la instalación normal tiene otro binario en el directorio superior. El archivo [usb-rtl8821cu.conf](../tools/usb-rtl8821cu.conf) añade GRO, POLLOUT y el búfer corto. El [script de sesión](../tools/usb-rapido) versionado incluye además la marca opcional `return-24` y su limpieza. El script instalado durante la captura carecía de esas dos líneas. La marca no estaba habilitada.

| Artefacto instalado | SHA-256 de referencia |
|---|---|
| `usb-rapido/filin` | `47d9ba1df8f8455d60eb655f3aa38ae643837623d0ddcb430fa3c3480d7343bf` |
| `luftlift` | `6b594489ee840d5e84cd4d17360de8426a4315010820248786e9e4c000c5ca70` |
| `send.py` | `c91dbd62710d3a467becbb0fe0d7fe8df74bac4deec7315fe23c898868c4d530` |
| `usb-rapido/rtw88_usb.ko` | `8bf42d012087152b01a27c28684d3384a5a8be4312d895cae195742fa3cde937` |
| `usb-rapido/session` | `6d03596af2a7531c0aa03ddf302763defa852322dcc137722ecf83b2fa844369` |

Estos valores identifican artefactos concretos de ese equipo. Otra ruta de compilación, otra versión de Rust o un árbol de kernel distinto pueden cambiar la huella. El [despliegue específico del ensayo](../tools/deploy-filin-pair-baseline.sh) comprueba un SHA y una sesión concretos. Para instalar desde cero sigue el README y, solo si corresponde, la [guía de la USB rápida](usb-rates.md). El árbol del kernel, sus cabeceras y los módulos compilados se mantienen fuera de Git.

### Reproducir el perfil de radio

El instalador normal no añade los perfiles opcionales. Para reproducir el ajuste de la RTL8821CU, con la aplicación desactivada y después de instalar el servicio de sistema, se puede instalar el siguiente complemento

```bash
sudo install -m 0644 tools/usb-rtl8821cu.conf /etc/systemd/system/hytsidrop@usb.service.d/
sudo restorecon /etc/systemd/system/hytsidrop@usb.service.d/usb-rtl8821cu.conf
sudo systemctl daemon-reload
```

El módulo rápido se instala aparte. Para compilarlo, [build_usb_rates.sh](../tools/build_usb_rates.sh) espera el directorio `drivers/net/wireless/realtek/rtw88` de Linux 7.3.4 dentro de `target/diagnostico/ampdu-driver/linux-7.3.4/` y el árbol de desarrollo Fedora del kernel exacto en `target/diagnostico/fedora-7.3.4/devel/usr/src/kernels/7.3.4-100.fc43.x86_64/`. Comprueba la configuración y compara la sección de código del módulo de control con la de Fedora. Ante incompatibilidad conserva el controlador de la distribución.

En una sesión rápida recién iniciada, con la USB en reposo, se habilita primero el perfil de control. La última orden añade la variante de retención que estaba activa al guardar la base.

```bash
python3 -IB tools/esperar_awdl.py -t 0
sudo bash tools/filin-pair-profile.sh baseline
sudo bash tools/filin-pair-profile.sh check
sudo bash tools/filin-pair-profile.sh retain-on
```

El control usa `single-ack` y el arranque rápido del emisor. El ensayo de 3,89 MB/s se hizo antes de activar la retención. La sesión guardada usaba también `retain-pair`, con una corrección posterior para retransmisiones de un mismo par. La mejora de esa corrección aún no se había confirmado con el teléfono. Las variantes `burst`, `data-socket` y `return-24` estaban apagadas. Las marcas se eliminan al detener el servicio. Usa `sudo bash tools/filin-pair-profile.sh retain-off` en reposo para regresar al control.

## Volver atrás

**Solo código.** Con el árbol limpio, `git switch main` vuelve desde una rama experimental. Para recuperar la primera publicación en una rama nueva, calcula la variable `base` del inicio de esta guía y ejecuta `git switch -c recuperacion/base "$base"`. Los commits posteriores permanecen en sus ramas. Si un cambio ya se compartió, revísalo con `git show` y usa `git revert` con su identificador en una rama de corrección. Evita reescribir la historia compartida.

**Instalación local.** Cambiar de rama no modifica los programas ejecutados por systemd. Termina primero las transferencias y elige **Desactivar y salir**. Guarda los ajustes locales de `/etc/hytsidrop.conf` y los complementos de la unidad. Para omitir el perfil rápido en la siguiente activación crea `sudo touch /etc/hytsidrop-usb-rapido.disabled`. Recompila y repite la instalación normal del README desde la revisión recuperada. Si hay complementos personalizados, comprueba `systemctl cat hytsidrop@usb.service`. La marca solo desactiva el perfil rápido. Se puede retirar en reposo para volver a probarlo con el kernel compatible.

**Perfil experimental.** El script de sesión devuelve el módulo de fábrica cuando la USB queda libre. No retires un módulo mientras el adaptador esté en uso. Los respaldos de `filin-pair-profile.sh` y `deploy-filin-pair-baseline.sh` son distintos. Usa el mecanismo de restauración del mismo script con el que se instaló el cambio. Tras reactivar, verifica la unidad de usuario, la unidad de radio, la ruta de Internet y el registro de HT40. Comprueba una transferencia completa en ambos sentidos antes de dar por recuperada la velocidad.
