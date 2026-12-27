# Perfil USB bidireccional de Hytsidrop 0.2.0

Una vez preparado el equipo, **Externo · USB** selecciona este perfil en cada activación. No hay que iniciar un ensayo ni renovar un temporizador. La radio sigue bajo el control del usuario. Al cerrar la sesión USB se restauran los módulos de Fedora. El cambio de módulos compartidos puede cortar temporalmente Internet por `wlo1`. Hazlo desde una terminal local y sin transferencias en curso.

## Preparación inicial

El equipo de referencia usa Fedora 43, kernel `7.3.4-100.fc43.x86_64`, una RTL8821CU USB dedicada, una RTL8821CE interna con la ruta de Internet por `wlo1`, canal 149/HT40+ e iPhone 14. Se necesitan debugfs y tracefs. El perfil requiere un entorno que ya permita cargar estos módulos sin firma. Si Secure Boot o la política del kernel lo impiden, conserva los módulos de Fedora.

1. Completa la [instalación de Hytsidrop](../README.md#instalación-en-fedora-43). Instala las herramientas adicionales con `sudo dnf install tcpdump mokutil binutils kmod`.
2. Compila y valida [mac80211](mac80211-rx-ack-queues.md) y [rtw88](rtw88-rx-urbs.md#construcción-y-validación-local), incluido el último parche de arranque. El [instalador](../tools/install-usb-ba.sh) toma los módulos de `target/diagnostico/mac80211-rx-ack-queues` y `target/diagnostico/rtw88-rx-start`. Los binarios del kernel no se distribuyen en Git. No se requiere instalar el perfil anterior.
3. Con la USB activa en el modo normal, abre AirDrop en el iPhone con «Todos durante 10 minutos». Verifica el nombre del teléfono y evita otros dispositivos con el mismo nombre. Desde la raíz del repositorio, sin sudo, guarda la huella en la terminal.

```bash
pin=$(python3 -IB tools/par_ensayo_ba.py anclar 'Nombre exacto del iPhone')
```

4. Usa **Desactivar y salir**. Con la radio ya apagada, ejecuta en la misma terminal

```bash
test -n "$pin" && sudo bash tools/install-usb-ba.sh "$pin"
unset pin
```

5. Abre Hytsidrop, selecciona la USB y enciende el interruptor **AirDrop**. Para la primera prueba, deja AirDrop abierto en el iPhone hasta que el registro indique «estación verificada y lista para ambos sentidos». La huella identifica el certificado observado durante la vinculación, sin verificar la cuenta de Apple. Se conserva de forma privada junto a la última dirección verificada en el equipo. Evita publicar esos datos.

## Configuración y comprobación

El [complemento de systemd](../tools/60-usb-ba.conf) sustituye los comandos del perfil anterior solo en la instancia USB. La [sesión](../tools/usb-ba-session.sh) configura lotes de diez para envío, doce lecturas USB pendientes, lectura en lotes de hasta ocho tramas y un búfer para las confirmaciones. Evita negociar agregación desde tramas sin QoS. El socket de retorno adicional permanece desactivado. La opción **Block Ack experimental (USB)** de la bandeja controla la agregación de recepción y se puede desmarcar antes de reactivar la USB.

El [servicio de registro](../tools/par_usb.py) busca el iPhone y valida certificado, vecino y tramas de radio antes de vincular la estación. Si caduca, vuelve a buscarla. Con un cambio de dirección durante una sesión ya vinculada puede ser necesario desactivar y reactivar la USB. La recepción normal puede funcionar antes de terminar el registro.

```bash
systemctl is-active hytsidrop@usb.service hytsidrop-par-usb.service
journalctl -b -u hytsidrop@usb.service -u hytsidrop-par-usb.service -n 60
cat /sys/module/rtw88_usb/parameters/awdl_rx_urbs
cat /sys/module/rtw88_core/parameters/awdl_{rx_ack_no_ba,nonqos_no_ba}
```

Con el perfil cargado se esperan dos servicios activos y los valores `12`, `Y`, `Y`. Comprueba aparte el registro del teléfono. Para los resultados de las pruebas consulta [envío](ba-tx-resultado.md#prueba-manual-de-ida-y-vuelta-del-26-de-diciembre-de-2026) y [recepción](rtw88-rx-urbs.md#arranque-de-recepción-usb-27-de-diciembre-de-2026).

## Actualizar o volver al perfil anterior

Con la USB desactivada, recompila y repite la instalación de sistema y de usuario desde la misma cuenta. Se actualizan los programas y se conservan los módulos privados, el kernel de referencia y la vinculación. El instalador de sistema reescribe `/etc/hytsidrop.conf`. Conserva tus ajustes y el nombre visible.

Para omitir solo este perfil en la siguiente activación crea `sudo touch /etc/hytsidrop-usb-ba.disabled`. Si está instalado, se intentará el perfil USB rápido anterior. Para omitir ambos, usa `sudo touch /etc/hytsidrop-usb-rapido.disabled`. Retira las marcas que hayas creado para volver a la selección automática. Si el kernel cambia, la sesión descarta los módulos incompatibles. No se modifica el árbol de módulos de Fedora.
