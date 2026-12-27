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
PYTHONPATH=.:tools python3 -B -m unittest tools.test_rx_report_probe
bash tools/test_ensayo_ba_pollout.sh
bash tools/test_rtw88_ba_rollback.sh
bash tools/test_ba_fast.sh
```

El [ensayo C con USB simulado](../tests/test_rtw88_rx_urbs.py) extrae las funciones del árbol compilado. Revisa la entrega ordenada de 120 bloques por modalidad, el fallo de cada reserva parcial de URB, longitudes inválidas, reintentos y desconexión. No simula el firmware, la concurrencia real del bus ni el caudal de AirDrop.
