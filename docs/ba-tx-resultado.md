# TX Block Ack: PC → iPhone 14 estándar

## Resultado del 25 de diciembre de 2026

En `hytsidrop-ensayo-ba` (17:10:15–17:13, hora de Colombia), el alta v3 y la vinculación QoS TID 3 se confirmaron en el journal. La muestra de 32 MiB terminó con HTTP 200 en 108,210 s: **0,310 MB/s** (0,296 MiB/s). A las 17:13:34 el servicio registró la restauración. Los `AWDL ADDBA response sent` de filin corresponden a ADDBA iniciado por el iPhone, en el sentido contrario a la carga. No se registró `TX_OPERATIONAL` ni hubo captura independiente del tráfico saliente; **el ensayo no demuestra ni descarta TX BA/A-MPDU**. Los avisos de firmware se investigan por separado: su recuento por sí solo no identifica la radio ni el punto de fallo.

### Segundo ensayo: carga incompleta

25 de diciembre, 18:42:40–18:43:40 (Colombia, UTC−05:00), invocación `f7e4c52071dc4f99be4fdc966260d299`. El journal confirma `ALTA OK` a las 18:42:18. Según la salida del emisor, `/Ask` devolvió HTTP 200; `/Upload` avanzó a 9 110 024 bytes en 15,44 s, 13 828 904 en 30,86 s y 18 482 244 en 46,46 s. A los 52,68 s la escritura falló con `BrokenPipeError` tras 19 989 664 de 33 556 710 bytes, sin respuesta final de `/Upload`. La última muestra TCP (`tcp_acked=19826512 pending=False window=420480`) confirma progreso a nivel TCP y muestra una ventana no nula en ese instante; no identifica quién cerró la conexión ni por qué.

En la ventana revisada no aparecen caídas del servicio del ensayo, resets USB/TCP ni expiraciones de estación; el journal tampoco aporta datos de retransmisión de ese flujo. El kernel sí registró 57 avisos `failed to get tx report from firmware` del USB `rtw88_8821cu 1-1.3:1.0` entre 18:42:42,502 y 18:43:36,431. Son [expiraciones de informes TX](rtw88-tx-reports.md#significado-del-aviso), no un recuento de pérdidas. El fallo de descarga de firmware y el reset USB de las 18:41:42 fueron anteriores al alta. **No hay evidencia suficiente para atribuir el corte ni para afirmar una cancelación.**

### Ensayo HT40: BA operativo en el kernel, sin carga AirDrop

25 de diciembre, 23:03–23:06 (Colombia), invocación `e84b5f3c91dd44c3a371cae12f51a8fc`. El alta confirmó el perfil HT40/MCS7. La traza TX de TID 3 registró respuesta ADDBA exitosa, ventana de 64 y `operational` con retorno 0. Filin entregó 2 tramas (2164 bytes) al socket; rtw88 registró `ht40_considered=2`, `ht40_skip_ba=1`, `ht40_selected=1`, `ht40_desc_ok=1`, `ht40_desc_mismatch=0`, 2 completados USB y 2 informes TX OK. Esto verifica el camino local hasta el descriptor y el estado BA del kernel, pero no demuestra agregación de varias tramas por aire ni permite medir rendimiento de carga.

El primer `/Ask` agotó la espera sin estado HTTP y `/Upload` no empezó; no se sabe si apareció el aviso en el iPhone. A los **143,5 s** del alta (de 180 s), el buzón aceptó la solicitud de reintento para revalidarla, pero registró `ECONNREFUSED` antes de conceder el permiso. Por la excepción sin envoltorio, el origen más probable es la conexión TCP al endpoint AWDL fijado (el cliente HTTP local de `/peers` normalmente envuelve la negativa en `URLError`). El journal anterior no etiquetaba el paso ni permite atribuir la negativa al estado de AirDrop o al `stop` BA observado ~10 s antes. No hubo segundo `/Ask`. El helper ahora distingue la revalidación fallida de una solicitud no autorizada y etiqueta TCP/TLS y `/peers` en el journal. La restauración terminó normalmente.

## Qué cambia

- [Parche de mac80211](../patches/mac80211-awdl-ba-observe.patch), incremental sobre el árbol `minimum`: el RX del BSSID alternativo ya puede reconocer el diálogo antes de que vuelva la llamada que transmite la solicitud. Antes, `HT_AGG_STATE_SENT_ADDBA` se publicaba después del envío y el filtro RX descartaba una respuesta que llegara en ese intervalo. No hay evidencia de que ocurriera en la prueba del 25. Se mantiene el alcance por par/TID/BSSID, la validación del token y el timeout normal.
- La secuencia esperada es filin → `awdlibss0` con la misma MAC → TXQ de la estación TID 3 → `ieee80211_start_tx_ba_session` → `TX_START` → ADDBA → `TX_OPERATIONAL`. El [script](../tools/ensayo_ba.sh) abre una instancia privada de tracefs con reloj monotónico **antes del alta**; al restaurar vuelca al journal solo el par elegido, desactiva los eventos y elimina la instancia antes de descargar el módulo. No escribe `agg_status` ni ordena iniciar BA manualmente. Las líneas `awdl_tx_ba` llevan una generación (`cookie`), token y fase: `bound`, `driver_start` (retorno), `request` (SSN de la solicitud), `response_status`, `response_window`, `operational` (retorno), `response_timeout`, `stop` (razón interna del kernel).
- Filin conserva `ba_qos_total` en `/rx-metrics`, acumulado desde que inicia su bucle de radio. El rollback extrae el último intervalo cerrado antes de detener el USB: tramas preparadas, datagramas completos aceptados por `AF_PACKET`, errores de envío (incluye reintentos) y descartes del planificador AWDL. Si filin reinicia su bucle, estos totales vuelven a cero. Un datagrama aceptado por el socket no confirma entrega a la TXQ ni emisión por radio.

## Siguiente ensayo

Artefactos esperados: `target/diagnostico/ba-experiment/observe/net/mac80211/mac80211.ko` (parche aplicado sobre `minimum`, sin alterar el original) y `target/release/filin`. Para reconstruir, copiar el árbol `minimum` a `observe`, aplicar `mac80211-awdl-ba-observe.patch` desde el directorio `observe` sin que `git apply` herede el repositorio superior (`GIT_CEILING_DIRECTORIES` igual al padre absoluto de `observe`), y ejecutar `make -C <kernel-devel-Fedora> M=<observe-absoluto>/net/mac80211 -j6 modules`. Para filin: `cargo build --offline --release -p filin-rs`.

Desde una terminal **local**, durante una ventana de mantenimiento (se pierde temporalmente `wlo1`). Antes del reinicio, abre AirDrop en el iPhone 14 estándar y ancla el certificado que devuelve `send.find()` en la sesión del usuario. Confirma que el nombre mostrado corresponde a ese teléfono; si la búsqueda es ambigua, repítela con los otros equipos fuera de descubrimiento. Conserva la variable `pin` en la misma terminal. Solo el arranque de la unidad y el eventual `reset-failed` requieren privilegios:

```sh
bash tools/ensayo_ba.sh check
pin=$(python3 -IB tools/par_ensayo_ba.py anclar 'Nombre exacto del iPhone')
unit=hytsidrop-ensayo-ba.service
state=/run/hytsidrop-ensayo-ba
# Solo si la unidad anterior quedó en failed, tras confirmar su rollback:
# sudo systemctl reset-failed "$unit"
test -n "$pin" && test ! -e "$state" && \
sudo systemd-run --unit="$unit" --collect --service-type=exec --expand-environment=no \
  -p RuntimeMaxSec=9min -p TimeoutStopSec=infinity \
  -p "ExecStopPost=/usr/bin/bash -c 'if test -f $state/rollback.sh; then exec /usr/bin/bash $state/rollback.sh restore-auto; fi'" \
  /usr/bin/bash "$PWD/tools/ensayo_ba.sh" run "$(id -u)" "$pin"
```

1. En otra terminal, seguir `journalctl -fu hytsidrop-ensayo-ba.service`. Al ver **Ventana de selección abierta**, abrir AirDrop en el iPhone y ejecutar `python3 -IB tools/par_ensayo_ba.py verificar "$pin"` **sin sudo**. El pin es SHA-256 del DER completo; el operador confirma nombre y modelo al anclar. Si hay más de un endpoint para el pin, se rechaza aunque compartan certificado. Se puede repetir `verificar` durante los 120 s de selección. Justo antes de escribir, el alta repite TLS sobre la IPv6 y el puerto seleccionados, comprueba que no hayan cambiado vecino ni interfaces y exige MIF de esa MAC a 5745 MHz de menos de 2 s y evidencia reciente de la captura. La frecuencia es del MIF, no el canal global de filin. Estas comprobaciones reducen la carrera; no autentican las tramas por aire ni hacen atómica la escritura con las lecturas de estado.
2. Antes de enviar, si se dispone de **otro receptor** en monitor a 5745 MHz con el mismo ancho de canal y soporte de radiotap A-MPDU, capturar durante la ventana. Por ejemplo, en un sistema ya autorizado para capturar y con esa interfaz ya configurada, ejecutar la siguiente tubería; terminar con Ctrl-C al concluir la muestra. `LOCAL` y `PEER` son las MAC AWDL del PC y del iPhone en ese ensayo, no sus MAC de infraestructura. No usar `mon0` de la radio transmisora como prueba independiente.

   ```sh
   timeout --signal=INT 180s tcpdump -i "$MON_PASIVO" -y IEEE802_11_RADIO -s 128 -U -w - |
     python3 -B tools/medir_ba.py --local "$LOCAL" --peer "$PEER"
   ```

   El [analizador](../tools/medir_ba.py) resume sin guardar tramas: diálogo de salida por token, éxito con política inmediata y ventana no nula, DELBA, varias secuencias distintas bajo una referencia A-MPDU y bitmap BA comprimido que confirma al menos dos de ellas. `tx_ampdu_ba_after_addba > 0` respalda agregación tras un diálogo observado. Revisar también pérdida de captura y soporte del observador: cero coincidencias sin metadatos A-MPDU, con captura incompleta o sin segunda radio significa **no verificado**.
   `verificar` mantiene el anuncio Bluetooth de la búsqueda durante la captura y espera hasta 100 s tras la selección. Consulta el buzón de alta de la misma invocación sin consumir el permiso de envío. El anuncio termina al confirmar el alta o salir del helper; el proceso BLE tiene un límite propio de 165 s. Si falla la espera, consultar el diario de la unidad antes de repetir.

3. Para la prueba manual añadir `--from-fast --rtw88-probe --ht40-mcs7 --usb-release --ba-batch10 --ba-window --ba-start --manual` a `check` y a `run` tras el pin. Usar `RuntimeMaxSec=12min` para cubrir selección, captura y prueba. Tras **ALTA OK** hay seis minutos para enviar desde Hytsidrop y luego desde el iPhone. El helper no concede envíos en este modo. `--ba-start` permite que los datos TCP cortos del emisor entren directamente en QoS sin esperar un lote; omitirlo para comparar. Comprobar `short_payloads`, BA operativo y el tiempo de cada dirección por separado.

   Para la prueba con muestra en lugar de `--manual`, mantener AirDrop abierto. Tras **ALTA OK** y dentro de 180 s, ejecutar `python3 -IB tools/par_ensayo_ba.py enviar "$pin"` **sin sudo**. El comando verifica el tamaño y SHA-256 de `target/diagnostico/Hytsidrop-32MB.bin`, usa esos mismos bytes y comprueba el pin en la conexión real antes de `/Ask`. Confirmar HTTP 200 final de `/Upload` y recepción completa.
   - **Solo si `enviar` indica `Puedes ejecutar reintentar`**, se puede ejecutar manualmente `python3 -IB tools/par_ensayo_ba.py reintentar "$pin"` una vez, con el mismo UID, pin, muestra y alta. No se amplían los 180 s ni hay reenvío automático. El servicio vuelve a verificar las interfaces, el mismo vecino IPv6/MAC, TLS y el MIF del par a 5745 MHz de menos de 2 s antes de conceder el permiso. Si falla la revalidación o vence el plazo, no se envía nada. Se comprueban de nuevo la invocación y la vigencia justo antes de la nueva petición `/Ask`.
   - Solo habilita el reintento un timeout esperando el estado HTTP de `/Ask` sin datos de ese estado y antes de intentar `/Upload`. No habilitan el reintento el rechazo HTTP, una respuesta parcial, el timeout tras HTTP 200, un fallo al escribir `/Ask`, una desconexión sin resultado o cualquier intento de `/Upload` (también si fallan sus cabeceras o falta la confirmación final). La autorización vive en el buzón local de esa invocación y se basa en el resultado que comunica el cliente local autorizado por la misma conexión que recibió el primer permiso.
4. En el journal, si sube `socket_accepted` pero no hay `api_start_tx_ba_session`, revisar la asociación de la inyección a la TXQ y el disparo de rtw88. Si hay API pero no `bound`, revisar guardas de mac80211 y admisión de la estación. Si hay `request` y `response_timeout`, comparar por aire: una respuesta válida vista solo por el observador apunta al camino RX/filtros; una solicitud ausente o sin respuesta deja abiertas otras causas. Si `operational` tiene retorno 0 pero falta evidencia por aire, inspeccionar descriptores/firmware y la calidad de captura antes de interpretar el rendimiento. Un `stop` seguido por nuevas generaciones permite distinguir una sesión inestable de una que nunca inició.
5. Confirmar `Restauración terminada` y la ruta por `wlo1`, según [la guía de restauración](ibss-compact-kernel.md#ensayo-físico-temporal-pc--iphone-14-estándar). El script conserva el estado si falla la restauración del equipo. El journal de las trazas incluye la MAC del par; omitirla al compartirlo.

## Si `/Ask` se atasca tras el alta

En la invocación `34655641112748c4be56ce24daffdf8d` hubo **ALTA OK**, timeout en la espera de `getresponse()` de `/Ask` en el emisor y ningún intento de `/Upload`. El operador indicó que no apareció la solicitud. El mensaje de la versión anterior no distinguía ausencia de estado HTTP de cabeceras incompletas. El alta no certifica el trayecto posterior de la solicitud ni el estado de la app en el teléfono:

- **Antes de `/Ask`:** despertar Bluetooth/AWDL, conectar por IPv6/TCP/TLS y verificar el pin son pasos separados. El error histórico llegó después de estos pasos y de que la escritura local de `/Ask` retornara; esto no confirma entrega al teléfono.
- **Transporte tras conectar:** cambios de canal o vecino, pérdidas o un problema en el camino TX/RX posterior al alta pueden impedir que llegue la petición o regrese la respuesta. Para distinguirlo en otro ensayo, correlacionar la hora de `/Ask` con ACK y retransmisiones de ese mismo flujo y, si hay observador, con la captura por aire. Los ACK confirman transporte, no que iOS procese la solicitud. La coincidencia temporal con el alta no atribuye el fallo a BA ni a POLLOUT.
- **Receptor y aprobación:** aunque iOS reciba la petición, la disponibilidad de AirDrop, el procesamiento de la solicitud y la respuesta del usuario pueden retrasar la respuesta. Si no aparece el aviso, no hay evidencia de una aceptación pendiente ni de rechazo. Si aparece y se acepta, pero el emisor no ve HTTP 200, separar el procesamiento del receptor de la ruta de retorno. El timeout de socket de esta fase es de 55 s; no mide cuánto tardó en mostrarse el aviso.

## Validación local

- Parche aplicado con `git apply --check --whitespace=error`; módulo enlazado con MODPOST sobre kernel-devel Fedora `7.3.4-100.fc43.x86_64`, vermagic y tracepoint confirmados. Sin `vmlinux`, se omitió BTF.
- `cargo test --offline -p filin-rs`: 275 pruebas correctas; compilación de `filin` en release completada.
- `python3 -B -m unittest discover -s tools -p 'test_medir*.py'`: 22 pruebas correctas, entre ellas capturas sintéticas con flujo inverso, diálogo de token incorrecto, secuencias repetidas, wrap 4095→0 y bitmap insuficiente. `bash -n` y `ensayo_ba.sh check` completados.
- La validación local no incluyó un ensayo físico. La traza de restauración del segundo ensayo no se revisó aquí.

## Prueba manual de ida y vuelta del 26 de diciembre de 2026

La sesión de 15:11:11 a 15:17:11 (Bogotá) usó el iPhone 14 estándar y el perfil `--from-fast --rtw88-probe --ht40-mcs7 --usb-release --ba-batch10 --ba-window --ba-start --manual`. Se registró Block Ack de salida operativo para TID 3. El servicio terminó de restaurar el perfil rápido a las 15:17:35. El perfil experimental era temporal.

| Sentido | Bytes originales | Referencia, s | Referencia, MB/s | Ensayo, s | Ensayo, MB/s |
|---|---:|---:|---:|---:|---:|
| PC → iPhone | 279 394 207 | 64,744 | 4,315 | 26,613 | 10,498 |
| iPhone → PC | 279 394 207 | 41,596 | 6,717 | 31,973 | 8,738 |

El emisor del PC registró HTTP 200 y el receptor del PC guardó el número de bytes esperado. La velocidad útil divide los bytes originales por el tiempo local de carga o guardado según el sentido, sin el tiempo de aceptación. No se verificó el contenido byte a byte. Hay una observación por modo y sentido.

En la ida, TCP confirmó 10,558 MB al primer segundo y 52,401 MB a los cinco segundos. Entre los segundos 5 y 26, 18 de 21 intervalos de un segundo alcanzaron 10 MB/s. El menor dio 9,956 MB/s y el mayor 11,373 MB/s. Esas muestras incluyen bytes de transporte TLS. No acreditan un mínimo continuo de 10 MB/s. En la vuelta faltó una serie equivalente por segundo.

Al cerrar la sesión, filin contó 203 683 tramas QoS aceptadas, 399 con datos cortos, 2 566 llamadas con diez datagramas aceptados, cero descartes locales y cero pendientes. El controlador habilitó agregación en 203 681 descriptores. Los lotes de envío y los descriptores no demuestran cuántas tramas compartieron un agregado por aire. El tamaño de los lotes en el emisor del iPhone depende de iOS. Antes de modificar la recepción, medir por intervalo la entrada al monitor, el paso al TAP y los ACK TCP de retorno, conservando la configuración de salida como referencia.

## Recepción con lotes de ocho del 26 de diciembre de 2026

Con el iPhone 14 estándar, el perfil de ida y vuelta anterior y `--rx-batch8`, el registro confirmó el alta a las 18:49:02 de Bogotá. Entre las 18:50:50,767 y las 18:51:37,151 se guardó un vídeo de 279 394 207 bytes en 46,384 s, a 6,024 MB/s útiles. El SHA-256 coincide con la copia local de referencia. En la prueba de la tarde de igual tamaño se midieron 8,738 MB/s. Una observación por condición, a diferentes horas, no permite atribuir al cambio la caída del 31,1 %.

En las 464 ventanas de 100 ms que cubren la carga (inicio relativo entre 128 800 y 175 100 ms inclusive), el monitor recibió 330 133 tramas en 83 476 lecturas exitosas, 3,95 por llamada, con un máximo de ocho. Los conteos incluyen tráfico ajeno. No hubo truncamientos, descartes de AF_PACKET ni errores o saturación de TAP. Se observaron 206 098 MPDU con carga TCP, 13 333 con el bit Retry. El caudal de transporte incluye TLS y retransmisiones y se redujo durante varios segundos cerca del final.

Los 44 482 ACK TCP sin carga del retorno llegaron al socket de salida sin descartes locales. Se registraron 117 024 intentos con `would_block`, 42,633 s acumulados de espera por el socket y 2,644 s por disponibilidad AWDL. Las esperas se solapan con el avance de la recepción. El receptor siguió leyendo mientras esperaba para enviar. Queda por contrastar el retorno de ACK con y sin lotes bajo condiciones similares. La observación no demuestra pérdidas por aire ni identifica una causa única.

La sesión cerró con restauración automática de USB rápida y la ruta por `wlo1`. Se mantiene desactivada por defecto la [variante de lectura](../crates/filin-rs/RX-METRICS.md#lectura-de-ráfagas-en-linux).

## Siguiente prueba de recepción: búfer de retorno

El [perfil USB](../tools/usb-rtl8821cu.conf) ya pide `POLLOUT` para el retorno y arranca con `SO_SNDBUF` corto (64 KiB efectivos esperados). `--rx-ack-buffer` reutiliza la ampliación existente de `filin` (256 KiB solicitados, 512 KiB efectivos esperados) solo en el proceso temporal. No cambia las tramas, la decisión AWDL, el orden de entrega a `AF_PACKET`, los reintentos ni impone un límite de velocidad. El búfer es compartido por las tramas del monitor: más espacio puede suavizar la contrapresión de una ráfaga de ACK o desplazar la espera a la cola del kernel, aumentar la latencia de emisión y afectar también al tráfico de control.

1. Compilar `cargo build --offline --release -p filin-rs`. En `check` y `run`, conservar los parámetros y el binario de la prueba anterior. Para aislar una variable, usar este control A:

   ```bash
   flags=(--from-fast --rtw88-probe --ht40-mcs7 --usb-release --ba-batch10 --ba-window --ba-start --rx-batch8 --manual)
   bash tools/ensayo_ba.sh check "${flags[@]}"
   ```

   Para B, añadir `--rx-ack-buffer` al final de `flags` y repetir `check`. Pasar `"${flags[@]}"` después del pin en el `run` documentado arriba (`RuntimeMaxSec=12min`). La opción exige `--manual`. Probar solo iPhone → PC, después de **ALTA OK**. Omitir la opción vuelve al control; la restauración comprueba que la variable temporal no sigue en filin.
2. Verificar `monitor AF_PACKET SO_SNDBUF` en el journal. Registrar `effective_bytes`: se esperan 65 536 en A al arrancar y 524 288 en B. La variable verificada por el script solo confirma la selección; si el kernel no aplica un búfer mayor, B no valida la hipótesis. Mantener el mismo archivo, iPhone, posición, canal, perfil y tiempo de reposo entre muestras; hacer A/B/A y repetir alternadamente si hay señal de mejora.
3. Medir bytes guardados, SHA-256 y duración de la carga. En la ventana de cada carga comparar `return_send_error_classes.would_block / return_injected`, `return_hold_time_by_cause` (tiempo y distribución), `return_dropped`, pérdidas del monitor/TAP y Retry. Revisar los huecos de recepción y de guardado; que baje `would_block` no prueba menor latencia ni mayor caudal. Confirmar restauración como en el ensayo anterior.

En un espacio de red privado con un par veth y un drenaje deliberadamente lento, se verificaron 2048 datagramas sintéticos de 116 bytes, íntegros y en orden en cada brazo. Con 64 → 512 → 64 KiB efectivos hubo 55 → 27 → 55 `EAGAIN`. Esto comprueba la respuesta local de AF_PACKET bajo contrapresión y no predice el resultado por AWDL. La recepción física queda pendiente.

## Recepción con el búfer ampliado del 26 de diciembre de 2026

El iPhone 14 estándar envió el mismo vídeo con `--rx-batch8 --rx-ack-buffer`. El journal confirmó `effective_bytes=Some(524288)` al arrancar y el alta a las 22:03:23 (Bogotá). Entre las 22:04:43,918 y las 22:05:16,585 el PC guardó 279 394 207 bytes en 32,666 s. El SHA-256 coincide con el original y la recepción anterior.

| Métrica | 64 KiB, 18:50 | 512 KiB, 22:04 |
|---|---:|---:|
| Media útil (MB/s) | 6,024 | 8,553 |
| Duración (s) | 46,384 | 32,666 |
| ACK TCP sin datos | 44 482 | 36 875 |
| Intentos con `would_block` por trama de retorno inyectada | 2,631 | 1,631 |
| Espera acumulada del socket (s) | 42,633 | 21,270 |
| Espera acumulada por disponibilidad AWDL (s) | 2,644 | 1,779 |
| Retención máxima del retorno (ms) | 166,768 | 503,444 |
| MPDU entrantes con bit Retry (%) | 6,47 | 2,38 |

En las 326 ventanas de 100 ms entre 105 500 y 138 000 ms relativos, inclusive, se registraron 60 140 intentos bloqueados y cero descartes del monitor o del retorno, sin errores ni saturación de TAP. Las esperas se solapan con la recepción. Alrededor de los segundos 12 y 27 se frenó la entrada de datos durante cerca de un segundo. Al liberarse el retorno se leyeron 234 y 295 ACK de TAP en ventanas individuales. El RTL8821CU registró dos avisos de informes TX ausentes del firmware a las 22:04:55,602 y 22:05:10,602. La coincidencia temporal no demuestra que el firmware causara las pausas.

El archivo llegó 13,718 s antes. Hay una sola pasada por configuración en sesiones distintas, y también cambió la proporción de reintentos observados. Para aislar el efecto del búfer, repetir con 64 KiB en las mismas condiciones y correlacionar las retenciones con las purgas de informes del controlador. La mejor recepción anterior con BA sin lotes de lectura fue de 8,738 MB/s.

## Ensayo de recepción con liberación de ACK al completar USB

El [parche de rtw88](rtw88-rx-ack.md) permite comparar dos modos con los mismos módulos. A conserva la espera del informe del firmware. B libera la memoria de cada ACK TCP elegible al finalizar la operación USB. La variante no cambia la cantidad de ACK que genera TCP ni fija un límite de velocidad.

Tras compilar el parche y con la USB rápida en reposo, usar la secuencia de selección y restauración del ensayo manual de arriba. Mantener `RuntimeMaxSec=12min` y pasar los mismos argumentos a `check` y a `run` después del pin. El preflight con `--from-fast` requiere permisos de operador.

```bash
flags=(--from-fast --rtw88-probe --ht40-mcs7 --usb-release --ba-batch10
       --ba-window --ba-start --manual --rx-batch8 --rx-ack-buffer)
modo=--rx-ack-control
sudo /usr/bin/bash tools/ensayo_ba.sh check "${flags[@]}" "$modo"
```

1. Hacer A, luego B con `modo=--rx-ack-release`, y repetir A. Esperar la restauración y volver a verificar el iPhone en cada sesión. Omitir ambos modos selecciona el controlador USB anterior. El script rechaza combinar estos modos entre sí o con SGI.
2. Confirmar `awdl_rx_ack_release=N` en A o `Y` en B, el mismo búfer efectivo de 524 288 bytes y **ALTA OK**. Recibir el vídeo de 279 394 207 bytes desde el iPhone 14 estándar. El ensayo no inicia envíos. Conservar la posición del teléfono y verificar el SHA-256, los bytes guardados y el tiempo de recepción completo, incluido el arranque.
3. El helper consulta con `ss` las conexiones establecidas cada 200 ms aproximadamente. Arma el flujo cuando observa una sola conexión del par validado en `awdl0` al puerto local 8771 con al menos 65 536 bytes recibidos. Es un criterio para excluir sesiones cortas de descubrimiento, no una inspección de la petición HTTP. Hasta ese momento sigue la ruta habitual. Al detectar el cierre, ambigüedad o un cambio de identidad desarma la regla. El sondeo no es atómico con el cierre TCP.
4. Buscar `RX rtw88: flujo de retorno activo` y las muestras JSON de `RX rtw88:` en el journal del ensayo. El helper agrupa diez lecturas de aproximadamente 100 ms. Usar `mono_ms` para el instante de cada lectura y `rx_ack_last_purge_ns` para la última purga del flujo. Verificar los [contadores del controlador](rtw88-rx-ack.md#contadores) tras drenar. No atribuir al parche una pasada sin coincidencias, con la sonda interrumpida o sin selección efectiva en B.
5. Comparar esperas de socket y huecos de recepción en las métricas de filin, reintentos y errores USB. La referencia con el búfer ampliado es 32,666 s. Para alcanzar 10 MB/s de media con este vídeo deben transcurrir como máximo 27,939 s. Examinar también la velocidad por intervalos para detectar pausas aunque la media sea buena.

## Recepción con liberación de ACK en USB del 26 de diciembre de 2026

El iPhone 14 estándar envió el mismo vídeo con `--rx-ack-release` y 524 288 bytes efectivos de búfer. Entre las 22:40:19,650 y las 22:40:52,545 de Bogotá, desde las cabeceras de `/Upload` hasta el registro de guardado, llegaron 279 394 207 bytes en 32,895 s, a **8,494 MB/s**. El SHA-256 coincide con el de las dos copias anteriores del mismo tamaño. Frente a los 32,666 s anteriores, tardó 0,229 s más. Aquella sesión usaba el controlador previo y carecía del sondeo del flujo. Esta comparación histórica no sustituye el control A del mismo binario.

Las 330 ventanas de filin de 100 ms con `start_ms` entre 53 300 y 86 200, inclusive, cubren la carga y sus bordes. Se observaron 204 536 MPDU con carga TCP, 5486 con Retry (2,68 %), y 36 681 ACK sin carga en el retorno. Hubo cero `would_block`, frente a 60 140 en la recepción anterior, y cero tiempo de espera por socket. La espera acumulada por disponibilidad AWDL fue de 89,503 ms. No se registraron descartes del socket de monitor o del retorno ni errores o saturación de TAP. El máximo móvil de tráfico TCP fue de 10,294 MB/s en un segundo y 9,295 MB/s en diez segundos. Incluye TLS y retransmisiones.

La regla se armó unos 35 ms después de las cabeceras. Los 36 649 ACK seleccionados terminaron en USB, sin errores de envío ni de finalización. Ninguno entró en la cola de informes. El contador global de purgas tampoco cambió durante la carga. Las muestras del controlador están separadas por un máximo de 112 ms en el intervalo observado. La finalización USB no acredita recepción por el iPhone.

| Intervalo desde las cabeceras | Contadores acumulados de ACK seleccionados y completados en USB | Huecos entre lecturas con datos TCP |
|---|---:|---|
| 12,050–13,005 s | Ambos permanecieron en 14 331 | 486 y 308 ms, con una MPDU entre ambos |
| 27,152–27,999 s | Ambos permanecieron en 30 895 | 800 ms |

Los intervalos indican muestras sin avance, no el comienzo y fin exactos de cada pausa. El monitor continuó leyendo otras tramas. Se excluye el hueco inicial entre la petición anterior y la primera trama de la carga. Las dos frenadas se repitieron a unos 15 s de distancia aun sin purgas ni contrapresión visible en el socket. Falta determinar si los ACK tardan en pasar desde AF_PACKET hasta la selección en rtw88 o si hay una pausa en el enlace o el emisor. Para separarlo, medir con el mismo reloj la entrada en mac80211, la espera en su cola de transmisión y la llegada a rtw88. Incluso descontando dos segundos completos a modo de estimación, la media sería 9,04 MB/s.

La vinculación del par se desactivó después de la carga. Al cierre ya no se obtuvo una muestra de tasa de la estación. El total de la sesión incluyó 20 purgas del PHY, todas fuera de la carga observada. La restauración automática terminó con USB rápida activa en 149/HT40+, ruta por `wlo1` y sin parámetros ni directorios del ensayo.
