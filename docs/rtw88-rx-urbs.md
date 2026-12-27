# Recepción del iPhone con varias lecturas USB pendientes

La [última carga](ba-tx-resultado.md#recepción-con-liberación-de-ack-en-usb-del-26-de-diciembre-de-2026) utilizó una petición `/Upload` sobre una conexión TCP/TLS. El emisor de iOS decide cómo repartir los datos. Varios sockets de monitor que observen la misma radio pueden duplicar las tramas. El receptor no puede obligar al iPhone a enviar partes distintas de ese vídeo por varias conexiones.

El [parche de rtw88](../patches/rtw88-awdl-rx-urbs.patch) permite que el controlador solicite más bloques simultáneamente al adaptador. Cada solicitud USB, llamada URB, aporta un búfer de 32 KiB al mismo endpoint de entrada. El dispositivo entrega datos conforme están disponibles. El controlador no espera a que se llenen todos los búferes. Conserva una sola cola de consumo y TCP reconstruye el flujo en orden. La profundidad de la cola no multiplica la capacidad de radio ni impone un caudal objetivo.

## Modos

El parámetro de solo lectura `rtw88_usb.awdl_rx_urbs` se fija al cargar el transporte. Afecta a la recepción completa del RTL8821CU durante el ensayo, incluido el tráfico de control. No modifica el controlador PCIe, la tasa, el ancho de canal, la agregación RX del firmware ni el protocolo de AirDrop.

| Valor | Solicitudes de lectura | Medición |
|---|---:|---|
| 0, por defecto | 4 | Desactivada |
| 4 | 4 | Control |
| 12 | 12 | Variante con 256 KiB más de capacidad de lectura en vuelo |

En ambos modos medidos se reintentan solo las posiciones con un fallo de memoria, sin confundirlas con posiciones pendientes del arranque. Durante la desconexión se bloquean las nuevas solicitudes y se cancelan las URB antes de destruir la cola de trabajo. El tamaño de los bloques de lectura y la caché de búferes libres no cambian. El aumento de profundidad podría añadir latencia o presión de memoria si la cola de consumo se atrasa.

## Prueba manual

Preparar los módulos de esta guía y los de la [sonda de mac80211](mac80211-rx-ack-queues.md). Usar la [secuencia de alta y restauración](ba-tx-resultado.md#siguiente-ensayo) con el perfil USB rápido en reposo, límite de 12 minutos y los mismos argumentos en `check` y después del pin en `run`. El cambio de módulos interrumpe brevemente la conexión Wi-Fi. La prueba manual no inicia envíos.

```bash
flags=(--from-fast --rtw88-probe --ht40-mcs7 --usb-release --ba-batch10
       --ba-window --ba-start --manual --rx-batch8 --rx-ack-buffer --rx-ack-release)
modo=--rx-urbs=12
sudo /usr/bin/bash tools/ensayo_ba.sh check "${flags[@]}" "$modo"
```

- Comparar `--rx-urbs=12`, `--rx-urbs=4` y otra vez 12 con el mismo iPhone 14, vídeo, posición y condiciones de radio. Entre sesiones esperar la restauración. Omitir la opción recupera los módulos del ensayo anterior.
- Confirmar `awdl_rx_urbs`, `awdl_rx_ack_queues=Y`, búfer efectivo de 524 288 bytes y **ALTA OK** antes de iniciar el envío desde el iPhone. Medir el tiempo completo hasta el guardado y verificar tamaño y SHA-256. Con 279 394 207 bytes, 10 MB/s equivalen a 27,939 s.
- El selector de [ACK de retorno](rtw88-rx-ack.md) arma ambas sondas de ACK con el mismo flujo establecido. El diario agrupa diez muestras de unos 100 ms en cada línea JSON de `RX rtw88:`. Los campos se leen consecutivamente, por lo que un desfase de una muestra no basta para localizar una espera. Analizar deltas con `armed=1` y la misma `generation`. Solo mac80211 reinicia sus contadores al armarse.

## Primera recepción con 12 lecturas (26 de diciembre de 2026)

El alta terminó a las 23:04:42,887 de Bogotá. `/Upload` comenzó 204 s después, a las 23:08:06,595. El guardado terminó a las 23:08:48,360: 279 394 207 bytes en 41,765 s (6,690 MB/s), SHA-256 idéntico al de la recepción anterior. La sonda se interrumpió a las 23:08:06,619 sin registrar la activación del retorno. No usar esta muestra para decidir entre 4 y 12.

En las ventanas de filin 223300–265000 ms hubo 95 617 `would_block`, 36,195 s acumulados de retención por socket y 7332 reintentos entre 204 508 MPDU con carga. El 93,1 % se observó a 20 MHz. Sin descartes del retorno ni errores o saturación TAP. El mayor hueco entre lecturas tras la primera ventana fue de 82 ms.

Después del envío `iw dev awdlibss0 station dump` estaba vacío aunque `ibss_tx_ba` conservaba la vinculación. mac80211 puede retirar estaciones tras 60 s de inactividad; no quedó registrado el instante ni el motivo del fallo. En la repetición, iniciar la carga en los primeros 30 s tras el alta y comprobar `flujo de retorno activo`, `armed=1` y el avance de `rx_ack_usb_ok`. Si aparece el aviso de estación sin confirmar, repetir el alta.

## Repetición con 12 lecturas (26 de diciembre de 2026)

Alta a las 23:19:52,171 de Bogotá. La carga comenzó 14,615 s después y terminó a las 23:20:38,623. Llegaron 279 394 207 bytes en 31,837 s (**8,776 MB/s**), con el mismo SHA-256 que la copia anterior. Se activó el retorno a los 174 ms. La estación dejó de confirmarse 66 s después de guardar el vídeo. El control con cuatro lecturas y las mismas sondas sigue pendiente.

En las ventanas 48300–80000 ms de filin hubo 4685 reintentos entre 204 245 MPDU con carga, cero `would_block` y cero descartes de retorno. En las 300 muestras armadas de la generación 1, `rx_flight=12` y `rx_empty=0`. Los 36 118 ACK seleccionados completaron USB sin errores. No se midió su recepción por el iPhone.

| Segundos desde `/Upload` con `txq_stopped=1` observado | Profundidad máxima observada | ACK completados en USB sin avance |
|---|---:|---:|
| 13,274–14,216 | 268 | 15 626 |
| 28,293–29,252 | 289 | 32 755 |

En total, 556 ACK pasaron al menos 500 ms en la TXQ y el máximo fue 1 053 503 µs. Al vaciarse la cola tras cada pausa, `hwq_stop_aggregation_count` subió en uno; ambas paradas de hardware sumaron solo 1634 ns. La duración y la separación concuerdan con `ADDBA_RESP_INTERVAL` (1 s) y `HT_AGG_RETRIES_PERIOD` (15 s). La traza TID 3 quedó vacía; confirmar el TID efectivo y los intentos de ADDBA antes de atribuirles las pausas.

## Ensayo de negociación BA en la cola de retorno

Usar `--rx-urbs=12` en ambos modos. Añadir `--rx-ack-no-ba` a `check` y a `run` para la variante. Ambos usan el mismo binario nuevo; al omitir la opción se conserva la decisión normal. Confirmar `awdl_rx_ack_no_ba=Y` en la variante y `N` en el control. La traza `drv_ampdu_action` incluye TID 0 y 3 para estos ensayos; las llamadas a la API se filtran por TID 3 para evitar llenar el búfer con intentos por trama.

rtw88 puede programar una negociación de Block Ack al transmitir un ACK TCP sin QoS. La variante omite programarla solo para la TXQ TID 0 cuando el selector de liberación USB reconoce el ACK de la conexión armada. Conserva la transmisión del ACK, las sesiones activas y las decisiones para las demás tramas. Otros paquetes y trabajos ya pendientes todavía pueden iniciar una negociación.

`rx_ack_ba_candidate` cuenta ACK elegibles para programar el trabajo; `rx_ack_ba_skipped` cuenta los que no lo programaron por la opción. Son tramas, no solicitudes ADDBA por aire. Comparar deltas durante la carga: candidatos positivos, omitidos iguales a candidatos en la variante y cero en el control. Medir `txq_stopped`, `txq_sojourn_ge_500ms`, `rx_ack_usb_ok`, integridad y tiempo de guardado. Repetir con la misma posición y esperar la restauración entre ensayos.

## Interpretación

El fichero `rtw88_awdl_rx_usb` en debugfs contiene contadores de toda la radio USB. `rx_urbs` indica la profundidad configurada. `rx_flight` incluye solicitudes que se están enviando. `rx_empty` cuenta las finalizaciones que dejan el contador a cero antes de reponer una solicitud. Puede incluir el desmontaje, así que hay que medir sus incrementos durante la carga. No mide por sí solo cuánto tiempo estuvo vacía la cola ni si el dispositivo tenía datos pendientes.

`rx_ok` y `rx_bytes` cuentan operaciones y bytes USB válidos, incluidos descriptores y datos ajenos al vídeo. `rx_depth` y `rx_peak` indican la cola de bloques recibidos pendientes del consumidor y su máximo observado desde el arranque. Revisar también `rx_errors`, `rx_submit_errors`, `rx_retry_count` y `rx_overflow`. Una mejora requiere más caudal útil sin aumentar descartes ni pausas.

Si los ACK entran por `monitor_in` y `txq_depth` crece sin que avance `driver_txq`, revisar las paradas de la cola y `txq_sojourn_max_us`. Incluir `driver_direct` para los ACK que evitan la TXQ. Si `rx_ack_selected` avanza y `rx_ack_usb_ok` se congela, revisar la salida USB. Si dejan de llegar datos de vídeo sin espera local visible, la captura del enlace y el comportamiento del emisor siguen pendientes. La actividad USB global no acredita que el teléfono estuviera transmitiendo.

## Construcción y validación local

Partir de la compilación anterior de [rtw88 con liberación de ACK](rtw88-rx-ack.md#compilación-offline-y-pruebas). Usar un directorio nuevo.

```bash
set -e
old=$PWD/target/diagnostico/rtw88-rx-ack
base=$PWD/target/diagnostico/rtw88-rx-multi
driver=$base/rtw88/drivers/net/wireless/realtek/rtw88
devel=$PWD/target/diagnostico/fedora-7.3.4/devel/usr/src/kernels/7.3.4-100.fc43.x86_64
patch=$PWD/patches/rtw88-awdl-rx-urbs.patch
mkdir "$base"
cp -a "$old/rtw88" "$old/mac80211-awdl-private.symvers" "$base/"
(
    cd "$base/rtw88"
    export GIT_CEILING_DIRECTORIES="$base"
    git apply --check --whitespace=error "$patch"
    git apply --whitespace=error "$patch"
)
make -C "$devel" M="$driver" clean
make -C "$devel" M="$driver" KBUILD_EXTRA_SYMBOLS="$base/mac80211-awdl-private.symvers" -j6 modules
python3 -B tests/test_rtw88_rx_urbs.py "$driver"
# Generar el árbol que utiliza ahora --rx-urbs en ambos modos.
old=$base
base=$PWD/target/diagnostico/rtw88-rx-ack-no-ba
patch=$PWD/patches/rtw88-awdl-rx-ack-no-ba.patch
mkdir "$base"
cp -a "$old/rtw88" "$old/mac80211-awdl-private.symvers" "$base/"
(
    cd "$base/rtw88"
    export GIT_CEILING_DIRECTORIES="$base"
    git apply --check --whitespace=error "$patch"
    git apply --whitespace=error "$patch"
)
driver=$base/rtw88/drivers/net/wireless/realtek/rtw88
make -C "$devel" M="$driver" clean
make -C "$devel" M="$driver" KBUILD_EXTRA_SYMBOLS="$base/mac80211-awdl-private.symvers" -j6 modules
python3 -B tests/test_rtw88_rx_ack_no_ba.py "$driver"
python3 -B tests/test_rtw88_rx_urbs.py "$driver"
PYTHONPATH=.:tools python3 -B -m unittest tools.test_rx_report_probe
bash tools/test_ensayo_ba_pollout.sh
bash tools/test_rtw88_ba_rollback.sh
bash tools/test_ba_fast.sh
```

El [ensayo C con USB simulado](../tests/test_rtw88_rx_urbs.py) extrae las funciones del árbol compilado. Revisa la entrega ordenada de 120 bloques por modalidad, el fallo de cada reserva parcial de URB, longitudes inválidas, reintentos y desconexión. No simula el firmware, la concurrencia real del bus ni el caudal de AirDrop.

### Arranque de recepción USB, 27 de diciembre de 2026

El perfil persistente usa una copia del árbol `rtw88-rx-ack-no-ba` en
`target/diagnostico/rtw88-rx-start`. Aplicar en su subdirectorio `rtw88`
el parche incremental `patches/rtw88-awdl-nonqos-start.patch` y repetir
la compilación anterior con `base` apuntando a la copia. Ejecutar también
`python3 tests/test_rtw88_nonqos.py "$driver"` desde el repositorio.

`awdl_nonqos_no_ba=1` evita iniciar una sesión BA desde datos AWDL IPv6
inyectados sin QoS de la estación IBSS en TID 0, incluso antes de seleccionar
el flujo TCP. Se conserva el envío de las tramas y el tratamiento habitual de
los informes. El contador es `rx_ack_nonqos_skipped`. La liberación anticipada
sigue limitada al flujo seleccionado. El envío QoS TID 3 queda fuera del filtro.

En el mismo vídeo de 279 394 207 bytes, el envío sin alta tardó 43,450 s;
con alta, 34,480 s (21 ACK con más de 500 ms en la cola). Con el nuevo
controlador y el mismo binario filin, tardó 29,196 s (9,57 MB/s, SHA-256
idéntico). Se evitaron 200 solicitudes adicionales, se completaron 36 398 ACK
por USB, la espera máxima medida de los ACK seleccionados fue 801 µs y
hubo cero `would_block`.

La repetición tardó 32,15 s (**8,69 MB/s**). Se verificó la integridad del
vídeo y se registraron cero bloqueos del socket y cero errores USB. Los
reintentos Wi-Fi pasaron del 1,96 % al 3,65 % y se observaron seis huecos
de 197 a 275 ms. La causa de esos huecos sigue abierta. Falta repetir desde
arranque en frío y en sentido inverso con el [perfil persistente](usb-bidireccional.md).
