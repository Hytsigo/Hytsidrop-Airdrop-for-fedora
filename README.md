<img src="assets/icon.svg" width="64" height="64" alt="">

# Hytsidrop · AirDrop para Fedora · v0.2.3

Envía un archivo desde Fedora al iPhone y recibe fotos, vídeos y otros archivos desde el menú **Compartir → AirDrop** de iOS. Hytsidrop usa una conexión Wi-Fi directa mediante Apple Wireless Direct Link (AWDL), una ventana GTK 3 y un icono de bandeja.

**Estado experimental.** Se ha probado con Fedora 43, Sway, una RTL8821CU USB y un iPhone 14 estándar. El soporte depende del adaptador, el controlador, el canal permitido en tu región y la versión de iOS. Proyecto independiente de Apple, derivado de [airdropd](NOTICE.md).

[Instalación](#instalación-en-fedora-43) · [Uso](#enviar-y-recibir) · [Diagnóstico](#diagnóstico) · [Desarrollo y recuperación](docs/desarrollo.md) · [Licencia](LICENSE)

## Antes de instalar

- **Wi-Fi dedicado.** El perfil USB utiliza una Realtek RTL8821CU con `rtw88_8821cu`. La interfaz debe admitir monitor e IBSS. Conserva otra conexión para Internet. El perfil interno RTL8821CE es experimental y desconecta esa tarjeta de su red habitual mientras está activo.
- **Escritorio.** Usa una sesión Wayland con systemd de usuario, NetworkManager, polkit, bandeja y notificaciones. En Sway puedes usar Wofi, Waybar y Mako.
- **Bluetooth.** Para buscar un destinatario desde el PC hace falta un adaptador BLE activo. La transferencia de archivos viaja por Wi-Fi.
- **Privacidad.** El emisor compara el certificado TLS de la búsqueda con el que presenta el destino al conectar. Esto no verifica la identidad Apple del dispositivo. Confirma el destinatario y acepta únicamente solicitudes esperadas.

## Instalación en Fedora 43

Usa una terminal de tu sesión gráfica Wayland con la cuenta que recibirá los archivos. Si ya tienes el repositorio, entra en su carpeta. Para descargarlo por primera vez ejecuta estos comandos.

```bash
sudo dnf install git
git clone https://github.com/Hytsigo/Hytsidrop-Airdrop-for-fedora.git
cd Hytsidrop-Airdrop-for-fedora
```

Elige **una** de las dos opciones. Ambas instalan el mismo servicio de radio, la regla de polkit para tu cuenta, el receptor sin privilegios y el panel de escritorio. Revisa los scripts antes de conceder permisos de administrador.

### Opción A · Instalación guiada

```bash
./install.sh
```

Ejecuta el [instalador](install.sh) **sin sudo**. Comprueba la sesión y los adaptadores, muestra los paquetes que faltan, pide confirmación y te permite escoger tu nombre de AirDrop. Pulsa Intro en el nombre para conservar el actual o usar **Hytsidrop** en una instalación nueva. El asistente utiliza sudo para DNF y la instalación de sistema. La primera compilación necesita acceso a Internet y puede tardar varios minutos.

| Comando opcional | Para qué sirve |
|---|---|
| `./install.sh --check` | Revisa el equipo sin instalar ni pedir permisos. Devuelve 1 si faltan paquetes o hay algo que resolver antes de instalar. |
| `./install.sh --name "Portátil de Ana"` | Elige el nombre desde la terminal. |
| `./install.sh --yes` | Acepta la instalación y los paquetes que falten. Sudo puede pedir contraseña. |
| `./install.sh --skip-deps` | Omite DNF si ya preparaste las dependencias, por ejemplo con AyatanaAppIndicator3. |
| `./install.sh --help` | Muestra las opciones y sus combinaciones. |

### Opción B · Instalación manual paso a paso

**1. Instala las dependencias.** Esta selección usa AppIndicator3.

```bash
sudo dnf install git rust cargo gcc make systemd polkit NetworkManager iw iproute \
  bluez util-linux policycoreutils procps-ng gawk python3 python3-gobject python3-dbus \
  gtk3 libappindicator-gtk3 zenity libnotify xdg-utils desktop-file-utils
```

**2. Comprueba la sesión y el adaptador.** La primera orden debe mostrar una pantalla como `wayland-0`. Se muestra el nombre de cada interfaz reconocida. Puedes conectar la USB dedicada después de instalar.

```bash
echo "$WAYLAND_DISPLAY"
bash tools/adapter.sh usb || echo "USB RTL8821CU no detectada"
bash tools/adapter.sh internal || echo "Interna RTL8821CE no detectada"
```

**3. Compila como usuario.**

```bash
cargo build --release --locked --target-dir target
```

**4. Instala el [servicio de sistema](tools/install-system.sh) y después el [panel de usuario](tools/install-user.sh).** Solo el primer comando requiere sudo.

```bash
sudo bash tools/install-system.sh "$WAYLAND_DISPLAY"
bash tools/install-user.sh
```

**5. Opcionalmente, elige tu nombre.** También puedes [cambiarlo desde el panel](#cambiar-el-nombre-en-airdrop) en cualquier momento.

```bash
/usr/bin/python3 -IB desktop/display_name.py --save "Portátil de Ana"
```

### Abrir y actualizar Hytsidrop

Tras cualquiera de las dos opciones, abre **Hytsidrop** en Aplicaciones o ejecuta el siguiente comando. Abrir el panel deja la radio en su estado actual.

```bash
gtk-launch hytsidrop
```

Para actualizar, termina los envíos y selecciona **Desactivar y salir**. Desde la carpeta del repositorio en la rama `main`, ejecuta `git pull --ff-only` y repite la opción A o B con la misma cuenta. Se actualiza la pantalla Wayland en `/etc/hytsidrop.conf` y se conservan los ajustes adicionales, el nombre, las descargas y la vinculación existente. Omite el paso opcional del nombre si quieres mantenerlo.

**Perfil USB predeterminado en equipos preparados.** La versión 0.2.0 da prioridad al [perfil bidireccional para la RTL8821CU](docs/usb-bidireccional.md) con registro automático del iPhone vinculado. Se mantiene durante la sesión USB, sin temporizador. Al activarlo o detenerlo se puede interrumpir brevemente el Wi-Fi del PC.

La primera instalación usa los módulos de Fedora hasta que prepares los del kernel compatible y vincules el teléfono. Las actualizaciones conservan esa vinculación. Si el perfil no es compatible, Hytsidrop intenta el [perfil USB anterior](docs/usb-rates.md) si está instalado y, en su defecto, usa Fedora. Los [parches](patches/) incluyen experimentos alternativos. Aplica solo la secuencia documentada para tu perfil.

## Enviar y recibir

Abre **Hytsidrop** desde el menú de aplicaciones o Wofi en modo `drun`. El interruptor **AirDrop** controla tanto el envío como la recepción.

1. Selecciona **USB externo** y enciende **AirDrop** cuando vayas a transferir archivos. Si usas **Wi-Fi interno**, se pide confirmación antes de desconectar esa tarjeta de la red habitual.
2. Durante el encendido y el apagado, el panel y la bandeja muestran los minutos y segundos transcurridos. Espera a que aparezca **Activo**. El envío se habilita cuando el receptor anuncia su nombre. El registro del iPhone en el perfil bidireccional puede tardar algo más.
3. Al terminar, apaga **AirDrop** o elige **Desactivar y salir** en la bandeja. Espera a que termine la restauración antes de retirar la USB o cambiar de adaptador. Cerrar solo la ventana mantiene la sesión activa en la bandeja.

El perfil USB bidireccional carga sus módulos durante la sesión y recupera los de Fedora al apagarlo. Cada cambio puede interrumpir brevemente el Wi-Fi interno. Abrir el panel para cambiar el nombre o consultar los ajustes conserva el estado del interruptor.

El panel muestra el nombre visible, el canal que comunica la radio y el estado del receptor. En la bandeja puedes consultar el estado, abrir la carpeta o iniciar un envío. Las capturas muestran datos simulados.

<p>
  <img src="assets/panel.png" width="345" alt="Panel de Hytsidrop con recepción USB y confirmación obligatoria">
  <img src="assets/recepcion.png" width="345" alt="Progreso de una recepción simulada con velocidad y tiempo restante">
</p>

### Cambiar el nombre en AirDrop

En **Nombre en AirDrop**, pulsa **Editar**, escribe el nombre que verán los demás dispositivos y selecciona **Guardar**. Puedes usar entre 1 y 63 caracteres visibles, incluidos espacios y tildes, por ejemplo **Portátil de María**.

El cambio se aplica al enviar y recibir sin reiniciar la radio. Si el iPhone todavía muestra el nombre anterior, cierra y vuelve a abrir **Compartir → AirDrop**. La preferencia se guarda en `~/.config/hytsidrop/receiver-name` y tiene prioridad sobre el nombre de instalación. El nombre del sistema y la carpeta de descargas se mantienen.

### Del PC al iPhone

1. Desbloquea el iPhone, activa Wi-Fi y Bluetooth y selecciona **Todos durante 10 minutos** en AirDrop.
2. En Hytsidrop, selecciona **Enviar archivo…**, elige el archivo y comprueba el destinatario.
3. Acepta el aviso en el teléfono. Espera la confirmación final en el PC antes de retirar el adaptador.

### Del iPhone al PC

1. En Fotos o Archivos selecciona uno o varios elementos y pulsa **Compartir → AirDrop → Hytsidrop**, o el nombre que configuraste.
2. Acepta o rechaza el lote en la ventana, en la notificación o en el diálogo de aprobación. Si Fotos aún está preparando los archivos puede tardar en aparecer la solicitud. Sin respuesta, el receptor rechaza la solicitud pasado aproximadamente un minuto.
3. Busca los archivos en `~/Descargas/Hytsidrop`. El receptor evita sobrescribir los existentes y necesita espacio libre para los temporales.

**Preferir originales** está activo por defecto. Anuncia capacidades multimedia v3 para reducir conversiones de HEVC, HDR y HEIC. iOS decide qué recursos entrega. Para probar el modo compatible v1, desmarca la opción y vuelve a abrir AirDrop en el iPhone.

Al cerrar la ventana con la radio activa, Hytsidrop permanece en la bandeja. Pulsa su icono para ver el estado del receptor, abrir el panel o las descargas, o elegir **Enviar archivo…** con el receptor activo. Usa **Desactivar y salir** antes de desconectar la USB. Puedes incluir [las reglas de Sway](desktop/sway.conf) en tu configuración. Con Mako, añade una vez [estas reglas](desktop/mako.conf) y ejecuta `makoctl reload`. En las solicitudes de Hytsidrop el clic izquierdo acepta y el derecho rechaza.

## Diagnóstico

| Síntoma | Comprobación |
|---|---|
| No aparece la USB | Ejecuta `bash tools/adapter.sh usb` e `iw list`. Comprueba el controlador, los modos monitor e IBSS y el canal disponible. |
| El iPhone no aparece | Mantén AirDrop abierto, comprueba que la visibilidad siga vigente y revisa Bluetooth y `ip link show awdl0`. |
| Falta el aviso de aprobación | Verifica que la interfaz siga activa en la bandeja, la pantalla Wayland y el servidor de notificaciones. |
| El envío parece detenerse | Revisa el registro de la aplicación. Un HTTP 200 de `/Ask` confirma la aceptación. El de `/Upload` confirma la carga completa. |
| Empeora la recepción al activar Block Ack | Desmarca **Block Ack experimental (USB)** y reactiva el adaptador al terminar la transferencia. |

```bash
systemctl --user status hytsidrop-ui.service
systemctl status hytsidrop@usb.service
journalctl --user -u hytsidrop-ui.service -b -n 80
journalctl -u hytsidrop@usb.service -b -n 80
```

Si usas la tarjeta interna, sustituye `@usb` por `@internal`. Oculta nombres, direcciones e identificadores antes de compartir registros.

## Rendimiento y límites

La velocidad de envío es una media desde el inicio de la carga, descontando la cola TCP pendiente. En recepción se estima sobre el crecimiento de los archivos temporales durante los últimos 20 segundos. Para comparar envíos usa bytes originales divididos por los segundos hasta el HTTP final y por 1 000 000.

En el [ensayo temporal con lotes de diez](docs/ba-tx-resultado.md#prueba-manual-de-ida-y-vuelta-del-26-de-diciembre-de-2026) se midieron 10,50 MB/s hacia el iPhone 14 estándar y 8,74 MB/s hacia el PC con el mismo tamaño de vídeo. Fue una prueba por sentido. En las [dos recepciones posteriores con el perfil persistente](docs/rtw88-rx-urbs.md#arranque-de-recepción-usb-27-de-diciembre-de-2026) se midieron **9,57 y 8,69 MB/s** con el mismo vídeo. Falta repetir el envío al iPhone con esta última versión y medir ambos sentidos después de un reinicio. Las cifras describen este equipo y no garantizan una velocidad mínima.

La [variante de recepción por lotes](crates/filin-rs/RX-METRICS.md#lectura-de-ráfagas-en-linux) se puede comparar en una red virtual con `bash tools/bench_filin_queue.sh --rx`. Para medir el efecto con un iPhone hay que comparar el tiempo completo de guardado. El panel conserva la ventana móvil de 20 segundos.

El formato CPIO ODC admite menos de 8 GiB por archivo. Para archivos mayores el emisor usa la extensión afio large ASCII (`070727`), cuya interoperabilidad con iOS requiere más pruebas. El receptor admite ambas cabeceras y limita a 32 GiB tanto la entrada, incluida la sobrecarga del protocolo, como los datos descomprimidos del lote.

## Estructura del proyecto

| Ruta | Función |
|---|---|
| [filin-rs](crates/filin-rs/) | Radio, tramas AWDL, sincronización e interfaz `awdl0`. |
| [luftlift-rs](crates/luftlift-rs/) | Descubrimiento, TLS, solicitudes de AirDrop y recepción en disco. |
| [desktop](desktop/) | Interfaz GTK, aprobación, envío, progreso y bandeja. |
| [tools](tools/) | Instalación, unidades systemd, diagnóstico y pruebas. |
| [docs](docs/) | [Desarrollo y recuperación](docs/desarrollo.md), [mediciones](docs/velocidad-airdrop.md) y [plan de rendimiento](docs/plan-10-mbs.md). |
| [reports](reports/) y [research_notes](research_notes/) | Resultados y notas históricas. Consulta la fecha y el perfil de cada ensayo. |

El código de la aplicación se distribuye bajo [GPL-3.0-only](LICENSE). Consulta los [créditos, modificaciones y procedencia](NOTICE.md).
