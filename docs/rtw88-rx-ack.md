# Retirar el SKB del ACK TCP de retorno al completar USB

La [recepción de 8,553 MB/s](ba-tx-resultado.md#recepción-con-el-búfer-ampliado-del-26-de-diciembre-de-2026) tuvo dos frenadas cerca de los segundos 12 y 27, una retención máxima del retorno de 503,444 ms y dos avisos de informes TX ausentes. Hay que comprobar si las purgas de rtw88 incluyeron los ACK de este flujo y medir el efecto en la recepción.

## Cambio y alcance

El monitor de mac80211 pone `INJECTED|REQ_TX_STATUS` antes de interpretar radiotap, también cuando radiotap pide `NOACK`. Filin inyecta desde `mon0` por AF_PACKET RAW. Esos ACK TCP van en datos AWDL sin QoS y no pasan por la selección USB release de BA/TID 3. En rtw88, `rtw_tx` y `rtw_txq_push_skb` pueden pedir el informe. USB transfiere la trama y conserva su SKB original en `rtw_tx_report_enqueue`. Si aún lleva `sock_wfree`, su `truesize` sigue cargado al `SO_SNDBUF`. Cada alta rearma el temporizador global de 500 ms del 8821CU. Un SKB puede esperar más de 500 ms bajo carga. El SN compartido de 6 bits también hace ambiguos algunos emparejamientos C2H.

El [parche incremental](../patches/rtw88-awdl-rx-ack.patch) solo elige tramas sobre el RTL8821C **USB**, con la radio en primario 149, centro 151 y ancho 40. Comprueba el `skb->dev` original contra el ifindex de `mon0` en el mismo PHY, el VIF `awdlibss0` IBSS unido, la estación presente y la identidad local/par. Exige inyección `NOACK` con solicitud de informe, la encapsulación exacta de filin (`00:25:00:ff:94:73`, SNAP/AWDL, IPv6 directo a TCP), las MAC e IPv6 y los puertos del único flujo armado. Solo entra TCP ACK sin datos, con opciones TCP y ECE/CWR permitidos. Tramas de otra conexión, encabezados no admitidos (incluidas extensiones IPv6), datos, SYN/FIN/RST, QoS, fragmentos, fuera de canal y SKB sin propiedad AF_PACKET RAW con `sock_wfree` conservan su ruta. Las solicitudes de estado Wi-Fi del socket, marcas de tiempo y estado privado también la conservan.

Con la variante activa se omiten `SPE_RPT` y el SN del informe antes de escribir al HCI. Se conserva `REQ_TX_STATUS` para evitar la rama de estado sintético de USB. Cada original seleccionado, incluidas las tramas dentro de una URB agregada, sale por `ieee80211_free_txskb` en el callback, sea la URB correcta, corta o fallida. Se mantiene la ruta de descarte si no se pudo enviar la URB. Los bytes de la trama, `NOACK`, tasas, política de reintentos, orden de encolado y generación de ACK TCP no cambian. La retirada pierde la copia de estado TX del monitor para esas tramas. USB correcto solo confirma la transferencia al dispositivo. `dev_kfree_skb_any` puede diferir la liberación efectiva desde IRQ.

## Contrato de integración

- El módulo `rtw88_core` expone el parámetro `awdl_rx_ack_release=0|1`, `0444`, por defecto `0` (`N`). Con `awdl_ba_probe=1`, `0` permite observar el flujo armado con el comportamiento anterior y `1` aplica la retirada. `awdl_ba_usb_release` continúa controlando los datos QoS por separado. La sonda y el control de flujo solo se publican en el PHY 8821C USB.
- El símbolo de la ABI es `rtw_core_init_awdl_rx_ack`. Usar los módulos rtw88 de la misma compilación, incluidos USB y PCIe al reemplazar el núcleo compartido. La política nueva solo actúa en USB. El único export privado de mac80211 que necesita el core sigue siendo `ieee80211_awdl_ba_txq_operational`. Reutilizar `target/diagnostico/rtw88-usb-release/mac80211/net/mac80211/mac80211.ko`.
- El archivo `/sys/kernel/debug/ieee80211/phyN/rtw88_awdl_rx_ack_flow` admite solo escritura, con modo `0200` y `CAP_NET_ADMIN`. En una única operación se escribe `IFINDEX_MON0 MAC_LOCAL MAC_PAR IPV6_LOCAL IPV6_PAR PUERTO_REMOTO` (seis campos con un espacio, IPv6 link-local sin `%zona`, puertos decimales, salto de línea opcional). El puerto local es `8771`. Antes de escribir, el ensayo debe haber validado el par con TLS/MIF/alta IBSS y confirmado la conexión entrante **establecida** del mismo iPhone, con la tupla real de `awdl0`. El puerto anunciado por el iPhone en descubrimiento no es el puerto efímero. La verificación de identidad y de la conexión corresponde al ensayo. El controlador valida el alcance de la regla y la estación, pero no autentica paquetes ni rastrea el cierre TCP.
- Arranca desarmado. Los paquetes anteriores al armado siguen su ruta normal. Una escritura `off` (nuevo descriptor de archivo) desarma para decisiones nuevas. Los SKB ya clasificados conservan la decisión. Desarmar al cerrar la conexión o perder el alta, antes de reutilizar esa tupla o quitar las interfaces. Para comparar el comportamiento original, usar `0` con el mismo contrato de armado; para restauración completa, volver al juego `rtw88-usb-release` anterior.

### Contadores

Deltas en `/sys/kernel/debug/ieee80211/phyN/rtw88_awdl_ba_tx`. Son acumulados por vida del dispositivo y no se reinician al armar/desarmar. Las lecturas no son una instantánea atómica.

| Clave | Qué cuenta |
|---|---|
| `rx_ack_matched` | Coincidencias de interfaz, radio, flags y paquete, antes de revisar el propietario y las solicitudes explícitas de feedback. |
| `rx_ack_skip_owner`, `rx_ack_skip_feedback` | Coincidencias que siguen la ruta normal por propiedad del SKB o petición de feedback, respectivamente. Se evalúan en ese orden. |
| `rx_ack_selected` | Coincidencias marcadas para retirar en USB. Cero esperado en A. |
| `rx_ack_usb_ok`, `rx_ack_usb_err`, `rx_ack_usb_submit_err` | Originales elegibles con URB completa, con URB corta/fallida o descartados por error inmediato de submit. Mismo criterio en ambos brazos. |
| `rx_ack_sock_truesize` | Carga acumulada de los SKB elegibles que aún tienen `sk` y `sock_wfree` en el callback USB. No es ocupación instantánea. |
| `rx_ack_report_queued`, `rx_ack_report_c2h`, `rx_ack_report_purged` | En A, altas, emparejamientos C2H (cualquier estado, no confirma ACK RF) y descartes por la purga. En B deben quedar a cero para el flujo marcado. Los informes de otros paquetes siguen existiendo. |
| `rx_ack_last_purge_ns`, `rx_ack_purge_age_lt_*ms`, `rx_ack_purge_age_ge_1024ms` | `CLOCK_MONOTONIC` en ns de la última purga que incluyó el flujo (cero inicial) e histograma de edad de esos SKB desde el callback USB, con límites <1, <2, …, <1024 y ≥1024 ms. |

## Verificación

Comparar A/B/A con los mismos módulos y parámetros BA, el mismo `SO_SNDBUF` efectivo, el mismo vídeo y la misma radio/ubicación. Medir cuánto tardó en armarse cada brazo y comparar las ventanas posteriores al armado. En A, se espera `rx_ack_report_queued > 0` y carga de socket distinta de cero. Para sostener la hipótesis deben observarse purgas del flujo, con edades y tiempos que coincidan con las pausas y con las esperas de filin por socket. En B, tras drenar y sin fallos de registro/USB, `rx_ack_selected` debe coincidir con `rx_ack_usb_ok` y el flujo marcado no debe llegar a la cola de informes. Si hay `matched=0`, una muestra sin purgas en A o el armado llegó después de la pausa, el ensayo no verifica la hipótesis. Una caída de informes se deriva de la política y por sí sola no prueba que hayan desaparecido las pausas.

Comparar las esperas más largas por socket, `would_block` por retorno inyectado, ventanas sin progreso, descarte de retorno/monitor/TAP, duración, bytes y SHA-256. Revisar también reintentos, esperas AWDL y progreso iPhone→PC. Si se dispone de otra radio pasiva, verificar los ACK TCP de retorno y las retransmisiones del mismo flujo por aire. Una mejora en `POLLOUT` que desplace las esperas a USB o firmware puede empeorar la entrega. La prueba física sigue pendiente.

## Compilación offline y pruebas

Desde la raíz del proyecto, compilar en un destino nuevo. El directorio `base` debe estar libre.

```sh
old=$PWD/target/diagnostico/rtw88-usb-release
base=$PWD/target/diagnostico/rtw88-rx-ack
devel=$PWD/target/diagnostico/fedora-7.3.4/devel/usr/src/kernels/7.3.4-100.fc43.x86_64
patch=$PWD/patches/rtw88-awdl-rx-ack.patch
driver=$base/rtw88/drivers/net/wireless/realtek/rtw88
mkdir -- "$base" &&
cp -a -- "$old/rtw88" "$old/mac80211-awdl-private.symvers" "$base/" &&
(
    cd "$base/rtw88" &&
    export GIT_CEILING_DIRECTORIES="$base" &&
    git apply --check --whitespace=error "$patch" &&
    git apply --whitespace=error "$patch"
) &&
make -C "$devel" M="$driver" clean &&
make -C "$devel" M="$driver" \
    KBUILD_EXTRA_SYMBOLS="$base/mac80211-awdl-private.symvers" -j6 modules
```

```sh
cc -std=c11 -O2 -Wall -Wextra -Werror \
   -fsanitize=undefined -fsanitize-undefined-trap-on-error \
   -I "$driver" tests/rtw88-rx-ack-frame.c -o "$base/test-frame" &&
"$base/test-frame" &&
python3 -B tests/test_rtw88_rx_ack_completion.py "$driver"
```

La compilación local completó MODPOST para Fedora `7.3.4-100.fc43.x86_64`, con vermagic y referencia al símbolo ABI nuevo en USB, PCI y SDIO. BTF se omitió por falta de `vmlinux`. Los tests ejercitan el lector de tramas real con ACK de 20 a 60 bytes de cabecera y casos negativos, y el callback real con dobles de prueba para URB correcta, corta y fallida, mezclando ACK del control y la variante, QoS de la variante anterior y tráfico ordinario. Los tests no prueban el firmware ni el tiempo de liberación en la radio.
