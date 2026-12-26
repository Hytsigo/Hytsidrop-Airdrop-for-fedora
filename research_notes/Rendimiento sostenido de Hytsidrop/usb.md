# USB RTL8821CU en el equipo Hytsidrop

## Topología, enlace real y hubs

### Takeaway
El adaptador RTL8821CU (0bda:c811) se conecta en el Bus 003, en el puerto 2 del root hub, y negocia High Speed (480 Mb/s); el enlace USB no es el cuello del rendimiento sostenido de Hytsidrop.

### Cited Findings
- Topología observada con `lsusb -t` y sysfs: el Bus 001 tiene root hub `xhci_hcd/4p` (480M) con cuatro puertos: el puerto 1 lleva un hub (Dev 002, 1a86:8095), el puerto 2 un teclado (Dev 003, 046d:c31c), el puerto 3 una cámara (Dev 005, 30c9:0035) y el puerto 4 un radio Bluetooth (Dev 006, 0bda:b00e) — `/sys/bus/usb/devices/1-0:1.0`.
- El hub del Bus 001 (1a86:8095) tiene `maxchild=4` y driver `hub`; su primer puerto lleva el dispositivo 1-1.1 (1a81:2232, "Lenovo Gaming Mouse", driver `usbhid`, speed 12) — `/sys/bus/usb/devices/1-1`.
- El Bus 002 tiene root hub `xhci_hcd/2p` (10000M) y no tiene dispositivos en ningún puerto — `/sys/bus/usb/devices/2-0:1.0`.
- El Bus 003 tiene root hub `xhci_hcd/4p` (480M); el puerto 2 lleva el dispositivo 3-2 (0bda:c811, "802.11ac NIC", driver `rtw88_8821cu`) — `/sys/bus/usb/devices/3-0:1.0/usb3-port2`.
- El enlace del dispositivo 3-2 se confirma con `lsusb -v`: "Bus 003 Device 004: ID 0bda:c811 ... Negotiated speed: High Speed (480Mbps)" — `/sys/bus/usb/devices/3-2/speed`.
- El Bus 004 tiene root hub `xhci_hcd/2p` (10000M) y no tiene dispositivos en ningún puerto — `/sys/bus/usb/devices/4-0:1.0`.
- El dispositivo 3-2 tiene symlink `port -> ../3-0:1.0/usb3-port2`, por lo que su puerto lógico es el puerto 2 del root hub del Bus 003 — `/sys/bus/usb/devices/3-2/port`.
- La interfaz 3-2:1.0 tiene driver `rtw88_8821cu` y aparece en `/sys/bus/usb/drivers/rtw88_8821cu/bind`; la interfaz de red `wlp3s0f4u2` tiene device → `../../../3-2:1.0`, driver `rtw88_8821cu` y subsystem `usb` — `/sys/bus/usb/drivers/rtw88_8821cu/bind`.
- La interfaz interna `wlo1` tiene device → `../../../0000:01:00.0`, driver `rtw88_8821ce` y subsystem `pci`; el selector de modos (`tools/adapter.sh`) empareja `usb` con interfaces `wl*` cuyo driver es `rtw88_8821cu` y subsystem `usb` — [Source](../../tools/adapter.sh).

### Inferences
- El adaptador USB usado por el modo `usb` de Hytsidrop es el de `wlp3s0f4u2`, vinculado a `0bda:c811` en el Bus 003, puerto 2.
- Los buses 002 y 004 son capaces de SuperSpeed (speed 10000 en sus root devices, según la tabla de velocidades de la ABI de sysfs), pero el dispositivo 0bda:c811 es USB 2.0 (bcdUSB 2.00), así que un cambio de puerto a un bus USB 3.0 no cambiaría el enlace negociado.

### Gaps
- No se interpretó el significado de los enlaces `peer` cruzados que aparecen en sysfs entre root hubs (p. ej., `usb1-port1` ↔ `usb2-port1`, `usb3-port2` ↔ `usb4-port2`); no hay fuente que lo aclare en esta vista.

## Alimentación y autosuspend

### Takeaway
El dispositivo 0bda:c811 es bus-powered con 500 mA y su control de autosuspend está en `on`, por lo que el kernel no permite autosuspend para ese dispositivo.

### Cited Findings
- El dispositivo 3-2 tiene `bMaxPower=500mA`, `version=2.00` (bcdUSB 2.00) y la configuración tiene `bmAttributes=0xa0` (Bus Powered | Remote Wakeup, según `lsusb -v`) — `/sys/bus/usb/devices/3-2`.
- La interfaz 3-2:1.0 tiene `bInterfaceClass=ff`, `bInterfaceSubClass=ff`, `bInterfaceProtocol=ff` y 5 endpoints bulk (ep_05, ep_06, ep_08, ep_84, ep_87) — `/sys/bus/usb/devices/3-2:1.0`.
- `/sys/bus/usb/devices/3-2/power/control` contiene `on`: según la documentación de power management de USB, `on` significa que el dispositivo debe reanudarse y el autosuspend no está permitido — [Source](https://docs.kernel.org/driver-api/usb/power-management.html).
- `/sys/bus/usb/devices/3-2/power/autosuspend_delay_ms` contiene 2000 (valor por defecto del retraso de inactividad) — `/sys/bus/usb/devices/3-2/power/autosuspend_delay_ms`.
- `/sys/bus/usb/devices/3-2/power/runtime_status` contiene `active` y `runtime_suspended_time` contiene 0, es decir, no hay suspensión registrada en el intervalo observado — `/sys/bus/usb/devices/3-2/power/runtime_status`.
- `/sys/bus/usb/devices/3-2:1.0/supports_autosuspend` contiene 0, por lo que la interfaz no declara soporte de autosuspend — `/sys/bus/usb/devices/3-2:1.0/supports_autosuspend`.
- El hub 1-1 tiene `power/control` = `auto` (autosuspend permitido) — `/sys/bus/usb/devices/1-1/power/control`.
- `/sys/module/usbcore/parameters/autosuspend` contiene 2 (parámetro de valor por defecto del retraso de autosuspend de usbcore) — `/sys/module/usbcore/parameters/autosuspend`.

### Inferences
- No conviene "priorizar" el USB activando autosuspend para el dispositivo 0bda:c811: el control está en `on`, la interfaz no declara soporte de autosuspend y la interfaz se usa durante las transferencias, por lo que el autosuspend no añadiría throughput.
- La alimentación es del bus (bus-powered, 500 mA), sin alimentación externa para el adaptador.

### Gaps
- No hay cambios aplicados (sin sudo ni escrituras), por lo que el estado de autosuspend es el observado, no una modificación.

## Contención systemd y análisis de prioridad/cambio de puerto

### Takeaway
El servicio del modo `usb` está contenido por systemd (KillMode=mixed, MemoryMax=2G, TimeoutStopSec=25, Conflicts) y drop-ins; el análisis de "darle prioridad al USB" o "cambiarlo de puerto" no está respaldado por las cifras observadas.

### Cited Findings
- `/etc/systemd/system/hytsidrop@.service` tiene `KillMode=mixed`, `MemoryMax=2G`, `TimeoutStopSec=25`, `Conflicts=airdropd.service hytsidrop-v2.service` y `ExecStart=/usr/local/libexec/hytsidrop/start-radio %i` — `/etc/systemd/system/hytsidrop@.service`.
- `/etc/systemd/system/hytsidrop@usb.service.d/mode.conf` tiene `Conflicts=hytsidrop@internal.service` — `/etc/systemd/system/hytsidrop@usb.service.d/mode.conf`.
- `/etc/systemd/system/hytsidrop@usb.service.d/usb-rtl8821cu.conf` define `Environment=HYTSIDROP_TAP_GRO=1`, `Environment=HYTSIDROP_TX_POLLOUT_EXPERIMENT=1`, `Environment=HYTSIDROP_TX_SNDBUF_EXPERIMENT=short` — `/etc/systemd/system/hytsidrop@usb.service.d/usb-rtl8821cu.conf`.
- Puertos libres observados: el Bus 002 (2 puertos) y el Bus 004 (2 puertos) no tienen dispositivos; el Bus 003 tiene puertos 1, 3 y 4 sin dispositivos — `/sys/bus/usb/devices/2-0:1.0` y `/sys/bus/usb/devices/4-0:1.0`.
- El techo del enlace USB es 480 Mb/s = 60 MB/s (cálculo a partir del speed 480, ver la tabla de velocidades de la ABI de sysfs); el caudal sostenido de Hytsidrop es 6,45 MB/s ([Source](../../docs/fuentes-bandas-awdl.md)) y la referencia de "200 Mbps en otro PC" equivale a 25 MB/s nominales ([Source](luna.md)).
- El RTL8821CU es USB 2.0 según el datasheet de Realtek ("Complies with USB 2.0 for WLAN and BT controller") — [Source](https://www.realtek.com/Product/Index?cate_id=194&id=589&menu_id=291); además `switch_usb_mode=Y` solo aplica a chips que lo soportan, y el modo USB 2 (High Speed) es lo que se observa — [Source](controlador.md).

### Inferences
- "Cambiarlo de puerto" a un bus USB 3.0 (buses 002/004) no aumentaría el enlace: el dispositivo es USB 2.0 (bcdUSB 2.00) y seguiría negociando High Speed (480 Mb/s).
- "Darle prioridad al USB" (por ejemplo, forzar el dispositivo al bus USB 3.0 o habilitar autosuspend) no explica el bajo caudal: ni el techo USB (60 MB/s) ni la referencia de otro PC (25 MB/s) son el cuello frente a 6,45 MB/s.
- El cuello observado está en el enlace AWDL/radio (disponibilidad, pausas, pacing del teléfono), no en el USB del adaptador.

### Gaps
- No se realizó un replug (sin sudo ni cambios) para verificar empíricamente qué puerto daría mejor rendimiento; la conclusión se basa en los valores observados y en el datasheet.
- El dato "200 Mbps en otro PC" no está verificado en el checkout (se conserva como observación del plan, según luna.md).
