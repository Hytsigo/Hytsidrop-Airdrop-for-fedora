# Contrapresión TX BA/QoS: diagnóstico y mejora reversible

## Qué se observó

La muestra del 25 de diciembre a las 18:42 (iPhone 14 estándar, invocación
`f7e4c52071dc4f99be4fdc966260d299`) dejó, al restaurar:

- `prepared=14616`, `socket_accepted=14616`, `dropped=0`.
- `send_errors=40079`.
- `/Upload` confirmó unos 19,8 MB por TCP en 52,68 s y luego falló con
  `BrokenPipe`; la muestra TCP de ese instante aún tenía ventana no nula.
- El kernel registró 57 avisos de informe TX del firmware, separados de los
  errores de socket de filin y sin relación uno a uno con ellos.

Con el esquema anterior, `send_errors` mezclaba `EAGAIN`, `ENOBUFS`, otros
`errno` y escrituras cortas, e incluía reintentos de tramas todavía pendientes.
Por eso 40 079 / 14 616 ≈ 2,74 errores por trama no permitía distinguir entre
unas pocas tramas con muchos reintentos y casi todas con unos pocos, ni saber
cuánto se esperó por búfer de socket frente a la ventana AWDL. Tampoco había
avance en bytes ni tramas sin terminar. Aceptar en el socket no demuestra
entrega a la TXQ ni emisión por radio.

## Cobertura del POLLOUT existente

`HYTSIDROP_TX_POLLOUT_EXPERIMENT=1` solo se aplica a tramas con
`receiver_return`, es decir, al retorno PC → puerto efímero del iPhone. La carga
QoS de subida va del puerto efímero del PC al puerto 8771 del iPhone y tiene
`receiver_return=false`; por tanto, el experimento anterior no cubría la carga
BA/QoS.

Se añadió una variable separada, desactivada por defecto:

```sh
HYTSIDROP_TX_POLLOUT_QOS_EXPERIMENT=1
```

Con ella, una trama QoS pendiente detenida por `WouldBlock` pide
`POLLIN | POLLOUT` en el mismo `poll` de la radio, únicamente tras el
`WouldBlock` y con el mismo retroceso de 2 ms (`TX_POLLOUT_BACKOFF_US`) que el
retorno. El reintento sigue pasando por la compuerta AWDL (`try_send_data`), no
adelanta `POLLIN` de RX, no añade temporizadores, no descarta ni reordena la
trama pendiente y no cambia el reintento normal del bucle. Sin la variable, el
interés de la trama QoS vuelve a ser solo `POLLIN`; es reversible.

## Nuevas métricas en `ba_qos_total`

Se conservan las cuatro claves anteriores (`prepared`, `socket_accepted`,
`send_errors`, `dropped`) y el objeto completo se sigue copiando entre ventanas
cerradas. `tools/ensayo_ba.sh:179` continúa funcionando porque expande
`window["ba_qos_total"]` en el JSON. Solo hay agregados: no se guardan direcciones,
puertos, valores de `errno` ni contenido de tramas.

| Campo | Significado |
| --- | --- |
| `prepared_bytes` | Bytes de radiotap de las tramas BA QoS TID 3 preparadas. |
| `socket_accepted_bytes` | Bytes de las preparadas aceptadas completas por el socket. |
| `unfinished` | `prepared - socket_accepted - dropped`; con un solo hueco pendiente suele ser 0 o 1. |
| `send_error_classes` | Partición de `send_errors`: `would_block`, `enobufs`, `enomem`, `interrupted`, `device_unavailable`, `emsgsize`, `short_write`, `other`. La suma coincide con `send_errors`. |
| `retries_per_frame` | Tramas terminadas (aceptadas o descartadas) por errores primarios de socket mientras estuvieron pendientes: `zero`, `one`, `two`, `three`, `four_to_seven`, `eight_to_fifteen`, `sixteen_to_thirty_one`, `thirty_two_or_more`, `max`. |
| `held` | Tramas QoS que entraron al menos una vez en espera (`Hold`). |
| `hold_time` | Espera total desde la primera retención hasta aceptación o descarte: `bins`, `bin_sum_us`, `max_us`, `sum_us`, con cortes de 1, 5, 20, 65 y 250 ms. |
| `hold_time_by_cause` | La misma distribución separada en `would_block` (presión del socket, incluido el retroceso de POLLOUT), `awdl` (compuerta fija: par no escuchado recientemente) y `other`. |
| `pollout_wakes` | Resultados de reintentos despertados por un `POLLOUT` exclusivo: `useful` (enviada), `would_block` (renueva retroceso), `awdl`, `other`, `dropped`. Solo se incrementa con el experimento correspondiente activo. |

`retries_per_frame` cuenta tramas terminadas; `send_errors` cuenta intentos
fallidos, incluidos los de una trama que aún no termina. Por eso sus totales
pueden diferir durante una captura en curso. `hold_time_by_cause` registra tramos
cerrados cuando cambia la causa o termina la trama; un tramo todavía abierto al
extraer el resumen no se suma hasta cerrarse. La suma de causas coincide con
`hold_time.sum_us` para las tramas terminadas.

## Cómo leer el próximo ensayo

- Presión de búfer del socket: `send_error_classes.would_block` /
  `enobufs` / `enomem`, cola alta en `retries_per_frame`, y
  `hold_time_by_cause.would_block`.
- Espera por ventana AWDL: `hold_time_by_cause.awdl` y `pollout_wakes.awdl`.
- Error no esperado: `short_write`, `other`, `emsgsize` o
  `device_unavailable`; ahí conviene revisar clase concreta antes de atribuir
  lentitud a contrapresión.
- Avance y limpieza: `socket_accepted_bytes / prepared_bytes`, `unfinished`,
  `dropped` y, con el experimento QoS, `pollout_wakes.useful` frente a
  `would_block`.
- Si el resumen se extrae con una trama aún pendiente, `unfinished=1` puede ser
  normal; no equivale a descarte. Un `dropped>0` sí es un descarte del
  planificador AWDL (destino no par), no una pérdida por búfer.

## Comparación real control / POLLOUT QoS

Dos ensayos con la misma sonda rtw88, el mismo archivo de 32 MiB y HTTP 200
confirmado por el emisor; ambos con `Restauración terminada`. El control usó
`--rtw88-probe` sin `--pollout-qos` y la variante usó
`--rtw88-probe --pollout-qos` con `HYTSIDROP_TX_POLLOUT_QOS_EXPERIMENT=1`
verificado en el proceso. Los journal se anonimizan: no se conservan aquí
invocaciones, PHY, MAC ni rutas.

`tools/comparar_ba.py` procesó ambos journals sin necesidad de corregir el
parser y emitió esta comparación (caudal en MB/s; retenciones en s):

| Campo | Control | Variante | Delta variante − control |
| --- | ---: | ---: | ---: |
| `bytes_http` | 33 554 432 | 33 554 432 | 0 |
| `segundos_http` | 97,920 | 102,874 | +4,954 |
| `caudal_MB_s` | 0,342672 | 0,326170 | −0,016502 |
| `would_block` | 65 570 | 64 139 | −1 431 |
| `socket_accepted` | 24 548 | 24 573 | +25 |
| `would_block_por_aceptada` | 2,671093 | 2,610141 | −0,060952 |
| `retenciones_por_causa_s.would_block` | 50,275206 | 51,692519 | +1,417313 |
| `retenciones_por_causa_s.awdl` | 44,349257 | 47,232422 | +2,883165 |
| `retenciones_por_causa_s.other` | 0 | 0 | 0 |
| `despertares_utiles_pollout` | 0 | 15 | +15 |
| `colisiones_delta` | 9 095 | 9 138 | +43 |

La variante activó 15 despertares útiles de `POLLOUT` (y 6 terminaron en
compuerta AWDL según `pollout_wakes.awdl`), aceptó 25 tramas más y tuvo 1 431
intentos `would_block` menos. Aun así, ambas esperas por causa aumentaron
(+1,42 s de socket y +2,88 s de AWDL) y el HTTP 200 tardó 4,954 s más, con
menor caudal. En esta campaña de una pareja de ejecuciones el experimento
POLLOUT QoS no muestra mejora de la transferencia; tampoco permite atribuirle
el empeoramiento ni concluir causalidad. Los contadores BA son de la ventana de
filin y no se restan de los segundos HTTP; `would_block` es contrapresión local
del socket, no pérdidas ni retransmisiones por aire; las colisiones de PHY son
un agregado del driver y no identifican tramas; el script no verifica por sí
mismo HTTP 200 ni integridad. El journal de la variante registró además
descriptores con estación y `qsel_tid3`, `ampdu_flag`, `agg_en`, `0x13` (MCS7)
y ancho 40 MHz nominales, con `use_rate=0` y `no_fallback=0`; los del control
fueron equivalentes. Eso describe lo que el controlador marcó en los
descriptores, no qué A-MPDU salieron ni qué confirmó el iPhone por aire.

### Lectura para HT40 MCS7

El caudal de archivo observado, 0,343 MB/s (~2,74 Mbit/s), está muy por debajo
de los 135 Mb/s brutos nominales de HT40 MCS7 con un flujo y de los 65 Mb/s de
HT20 MCS7. La muestra RA de 135 Mbit/s (MCS7/40 MHz), los descriptores a 40 MHz
y `agg_en` no acreditan por sí mismos la tasa ni el ancho efectivos por trama ni
agregación A-MPDU por aire: sin una captura pasiva independiente no se puede
suponer agregación ni atribuir el bajo caudal al límite físico de HT40 MCS7.
La comparación es compatible con esperas de socket/AWDL y otros factores de la
ruta TX como dominantes, sin cuantificar su reparto ni descartar pérdidas,
retransmisiones o degradaciones reales por aire.

## Validación local

- `cargo test -p filin-rs --offline`: 278 pruebas correctas.
  - `rx_metrics::tests::ba_qos_diagnostics_partition_errors_retries_and_hold_time`
    comprueba partición de errores, histograma, bytes, `unfinished`, tiempos por
    causa y compatibilidad de claves.
  - `rx_metrics::tests::ba_qos_totals_survive_closed_windows_with_diagnostics`
    comprueba que los nuevos campos sobreviven el cierre de ventanas.
  - `runtime::tests::qos_saturation_holds_retries_and_delivers_same_frame_after_drain`
    llena un `UnixDatagram` no privilegiado, verifica dos `WouldBlock`, drena y
    confirma que la misma trama se acepta una sola vez y sin reordenarse, con
    los totales QoS esperados.
  - `runtime::tests::qos_hold_tracking_uses_same_backoff_without_receiver_return`
    comprueba el retroceso de 2 ms y la separación de causas para QoS sin
    `receiver_return`.
- `cargo build -p filin-rs --release --offline`: compilación release correcta.
- `python3 -B -m unittest tools.test_comparar_ba`: 14 pruebas correctas,
  incluidas las del journal real del control; el parser procesó los dos
  journals reales sin cambios.
- La comparación anterior es observacional y no modificó
  `tools/ensayo_ba.sh`, el controlador, el script de ensayo ni módulos del
  kernel.
