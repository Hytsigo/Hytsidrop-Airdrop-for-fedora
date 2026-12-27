# Sonda mac80211 para las pausas del ACK TCP de retorno

La [recepción con liberación al completar USB](ba-tx-resultado.md#recepción-con-liberación-de-ack-en-usb-del-26-de-diciembre-de-2026) conservó los huecos alrededor de 12 y 27 s, sin purgas del flujo ni `would_block`. El [parche incremental](../patches/mac80211-awdl-rx-ack-queues.patch) permite medir si durante esos huecos los ACK llegan al monitor de inyección, entran a la TXQ y pasan al driver. Se puede usar junto a la [sonda de rtw88](rtw88-rx-ack.md). No requiere cambios en ella ni añade símbolos exportados.

## Contrato para el ensayo

- El módulo se genera en `target/diagnostico/mac80211-rx-ack-queues/mac80211/net/mac80211/mac80211.ko`. Cargar con `awdl_rx_ack_queues=1`. `/sys/module/mac80211/parameters/awdl_rx_ack_queues` es de solo lectura (`0444`), `Y` con la sonda habilitada y `N` por defecto. Los archivos de la sonda solo se crean al habilitarla en una compilación con `CONFIG_MAC80211_DEBUGFS`.
- Para armar la sonda, abrir `/sys/kernel/debug/ieee80211/phyN/mac80211_awdl_rx_ack_flow` (`0200`, requiere `CAP_NET_ADMIN`). Desde un descriptor nuevo, escribir en una sola operación `IFINDEX_MON0 MAC_LOCAL MAC_PAR IPV6_LOCAL IPV6_PAR PUERTO_REMOTO`, igual que en rtw88. Usar IPv6 link-local sin `%zona`, puerto decimal del iPhone y puerto local fijo `8771`. Usar la conexión entrante establecida del par validado por el ensayo. Al armar, el kernel exige `mon0` y `awdlibss0` en ese PHY y con la MAC local, IBSS unido y el par AWDL registrado, autorizado y dado de alta en el driver. El ensayo valida la identidad y la tupla TCP.
- La sonda arranca desarmada. Una escritura de armado válida pone los acumulados a cero y aumenta `generation`. Escribir `off` desde un descriptor nuevo para desarmar. Se cierra el tiempo de las paradas abiertas, se congela el acumulado y se borra la tupla. Desarmar si se pierde el alta, antes de quitar interfaces y al cerrar la conexión. Los puntos observan la regla vigente al paso de cada trama. Para comparar totales, evitar los bordes del armado y dejar drenar. Una escritura inválida deja el estado anterior.
- Los contadores están en `/sys/kernel/debug/ieee80211/phyN/mac80211_awdl_rx_ack_queues` (`0400`). Abrir y leer entero cada ~100 ms. Cada línea es `clave valor` con entero decimal no negativo. `sample_ns` es `CLOCK_MONOTONIC` en nanosegundos, utilizable con el `mono_ms` del helper. `armed` vale 0 o 1. No calcular deltas entre generaciones. Los acumulados y el reloj de la muestra son coherentes entre sí. Las cinco señales instantáneas de TXQ/estación se obtienen inmediatamente después.

El filtro reconoce datos AWDL sin QoS y sin fragmentar, SNAP/AWDL con BSSID `00:25:00:ff:94:73`, IPv6 directo a TCP y ACK sin datos (opciones TCP y ECE/CWR permitidos). Comprueba las dos MAC, las dos IPv6 y los puertos. No requiere que radiotap pida `NOACK`, porque también se mide antes de interpretarlo. La sonda no exige que la radio siga en un canal concreto en todos los puntos. Una pausa por salida de canal debe quedar visible. Las lecturas no incluyen direcciones, puertos ni contenido. No se marca ni retiene ningún SKB. Se vuelve a comprobar el filtro en cada punto. El estado tiene tamaño fijo por PHY y no hay registros por paquete.

## Contadores de tramas

| Clave | Punto de observación |
|---|---|
| `monitor_in` | Entrada a `ieee80211_monitor_start_xmit` tras leer las longitudes radiotap y 802.11, antes de elegir VIF, canal y política radiotap. |
| `monitor_ready` | Pasó las comprobaciones de VIF/canal e interpretación radiotap, antes de `ieee80211_xmit`. |
| `txq_enqueued` | Entrada a la TXQ, antes de la admisión FQ, bajo el cerrojo FQ. Una trama descartada por límite puede aparecer también en `fq_dropped`. |
| `txq_dequeued` | Sale de FQ hacia el procesamiento TX tardío. |
| `driver_txq` | `ieee80211_tx_dequeue` devuelve la trama al driver. |
| `driver_direct`, `direct_pending` | Llamada directa `drv_tx` sin retorno por TXQ y pasos por la cola `pending` de ese camino, respectivamente. Varias reentradas pueden contar más de una vez en `direct_pending`. |
| `sta_ps_buffered` | Entra en el búfer unicast de power save del par. |
| `fq_dropped` | Descartes observados por CoDel o por las rutas de liberación FQ, incluido vaciado. No es un inventario de todos los descartes posibles. |
| `txq_sojourn_max_us`, `txq_sojourn_ge_100ms`, `txq_sojourn_ge_500ms` | Máximo y dos umbrales acumulados de permanencia en FQ para ACK extraídos. Se reutiliza el tiempo CoDel que mac80211 ya guarda, sin añadir datos al SKB. |

## Paradas, programación y profundidad

Para el perfil de filin, la cola esperada para estos datos es **TID 0, AC_BE**. `queue_mismatch` cuenta `monitor_ready` con un TID o cola de hardware diferente del esperado al armar. Debe ser cero para interpretar la profundidad, la programación y las paradas de hardware como correspondientes a la cola usada. Estas señales incluyen otras tramas si comparten la misma TXQ o cola de hardware.

| Clave | Interpretación |
|---|---|
| `txq_wake` | Llamada del VIF al callback `wake_tx_queue` del driver para el TID del par. |
| `txq_block_hw`, `txq_block_aql`, `txq_block_stop` | Llamadas a `ieee80211_tx_dequeue` que encuentran la cola hardware detenida, límite AQL o `IEEE80211_TXQ_STOP`. |
| `sched_block_aql`, `sched_block_deficit` | AQL y déficit en `ieee80211_next_txq`. rtw88 usa su propia lista y cola de trabajo. No se espera actividad en estos dos contadores con ese driver. |
| `txq_present`, `txq_depth`, `txq_stopped`, `txq_dirty` | Presencia de TXQ TID 0, número de tramas FQ más fragmentos, bit `STOP` y bit `DIRTY` (pendiente de despertar tras parada hardware). |
| `sta_ps_mask` | Bits 0, 1 y 2 para `WLAN_STA_PS_STA`, `WLAN_STA_PS_DRIVER` y `WLAN_STA_PS_DELIVER`. |
| `hwq_stop_mask` | Máscara actual de motivos del kernel para la cola hardware BE del VIF. Vale cero tras `off`. |
| `hwq_stop_<motivo>_ns`, `hwq_stop_<motivo>_count` | Tiempo acumulado del motivo, incluido cualquier tramo aún abierto, y número de activaciones del bit. Si ya estaba activo al armar, se cuenta una activación a partir de ese instante. Motivos simultáneos acumulan tiempo en paralelo. |

Los bits 0 a 10 de `hwq_stop_mask` representan, en este orden, `driver`, `ps`, `csa`, `aggregation`, `suspend`, `skb_add`, `offchannel`, `flush`, `tdls_teardown`, `reserve_tid`, `iftype_change`. Los deltas en nanosegundos detectan paradas completas entre dos muestras. No hace falta que el driver intente desencolar durante la parada para que la mida la sonda.

## Interpretar una pausa

1. Comparar `monitor_in` con los retornos inyectados de filin. Si ambos dejan de subir, comprobar si dejaron de llegar datos y de generarse ACK. Si filin avanza y `monitor_in` no, revisar el intervalo AF_PACKET → monitor y confirmar que la sonda sigue armada a la tupla correcta.
2. Si avanza `monitor_in` pero no `monitor_ready`, la diferencia está antes de `ieee80211_xmit`. Si crece `monitor_ready` pero no `txq_enqueued`, revisar `sta_ps_buffered`, `direct_pending` y `driver_direct`. Si sube `txq_enqueued` pero no `driver_txq`, correlacionar la profundidad, `fq_dropped`, los motivos de parada, las llamadas `txq_wake`, los rechazos al desencolar y el tiempo FQ al reanudar.
3. Si sube `driver_txq` o `driver_direct` durante la pausa, contrastar con `rx_ack_matched` y `rx_ack_usb_ok` de rtw88. Entrega al driver y finalización USB son hitos locales. Ninguno acredita transmisión por aire o recepción por el iPhone.

El power save dinámico de mac80211 solo actúa para VIF de tipo `STATION`. La transición del estado PS del par por el bit PM de la trama recibida solo aplica a `AP`/`AP_VLAN`. Eso descarta esos caminos como temporizadores propios de este IBSS. Todavía se pueden detectar paradas por una cola hardware compartida y quedan abiertas causas internas al driver, firmware o enlace. La periodicidad de 15 s sigue sin explicación.

## Compilación y verificación offline

Ejecutar desde la raíz del proyecto con el directorio de destino libre.

```sh
old=$PWD/target/diagnostico/rtw88-usb-release
base=$PWD/target/diagnostico/mac80211-rx-ack-queues
devel=$PWD/target/diagnostico/fedora-7.3.4/devel/usr/src/kernels/7.3.4-100.fc43.x86_64
patch=$PWD/patches/mac80211-awdl-rx-ack-queues.patch
src=$base/mac80211/net/mac80211
mkdir -- "$base" &&
cp -a -- "$old/mac80211" "$base/" &&
(
    cd "$base/mac80211" &&
    export GIT_CEILING_DIRECTORIES="$base" &&
    git apply --check --whitespace=error "$patch" &&
    git apply --whitespace=error "$patch"
) &&
make -C "$devel" M="$src" clean &&
make -C "$devel" M="$src" -j6 modules &&
modinfo -F vermagic "$src/mac80211.ko" &&
modinfo -F parm "$src/mac80211.ko" | grep '^awdl_rx_ack_queues:' &&
cmp "$old/mac80211/net/mac80211/Module.symvers" "$src/Module.symvers"
```

```sh
cc -std=c11 -O2 -Wall -Wextra -Werror \
   -fsanitize=undefined -fsanitize-undefined-trap-on-error \
   -I "$src" tests/mac80211-rx-ack-queues-frame.c -o "$base/test-frame" &&
"$base/test-frame" &&
python3 -B tests/test_mac80211_rx_ack_queues.py "$src" "$base"
```

MODPOST y enlace completados para Fedora `7.3.4-100.fc43.x86_64`. `Module.symvers` coincide byte a byte con la base. Se omitió BTF por falta de `vmlinux`. Las pruebas cubren el filtro de tramas real y el contador de transiciones y solapamientos de paradas. La validación no cargó módulos ni utilizó la radio.
