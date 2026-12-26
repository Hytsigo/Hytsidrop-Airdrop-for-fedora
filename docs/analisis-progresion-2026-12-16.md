# Análisis de la caída progresiva: recepción del 16 de diciembre

## Resultado

La traza experimental `target/diagnostico/serie-40FrlIS7` confirma que la tasa baja dentro de la misma recepción. El archivo verificado de **6 336 258 947 bytes** se recibió en **1385,897 s (4,57 MB/s de media)**. El medidor TCP registra **7,23 MB/s** en los primeros 120 s, **5,32 MB/s** en los siguientes y después se estabiliza entre **4,44 y 4,76 MB/s**. El monitor pasivo del flujo, alineado con el reloj de la muestra, también baja: aproximadamente **6,81 MB/s**, luego **5,00 MB/s** y más tarde **4,18–4,48 MB/s**.

La caída ya aparece antes de guardar el archivo: no parece explicarse principalmente por escritura en disco. Esta serie tampoco demuestra que el emisor sea el iPhone; siguen dentro de la hipótesis la disponibilidad/pacing de AWDL y la entrega de paquetes por radio, firmware y USB.

## Qué muestran las métricas

- Las MPDU con carga observadas bajan de unas **4946 por segundo** al inicio a **3129–3239 por segundo** en los tramos posteriores. El tamaño medio de carga útil permanece en el mismo orden.
- El bit Retry sube de **1,95 %** en los primeros 120 s a alrededor de **2,7–3,1 %** después. Ese aumento puede costar algo de capacidad, pero no explica por sí solo una reducción sostenida del caudal de aproximadamente un tercio.
- La suma de huecos de **5–20 ms** aumenta desde unos **32 s por cada 120 s** al inicio hasta aproximadamente **64–76 s por cada 120 s** en la mayor parte del resto de la carga. Los huecos periódicos de **65–250 ms** se mantienen cerca de **8 s por cada 120 s**. Esto apunta a menos tráfico dentro de las ráfagas; la cadencia larga de disponibilidad AWDL no muestra un cambio comparable.
- En los intervalos observados, `tap_rx_full`, `tap_rx_error`, los descartes AF_PACKET y los descartes qdisc no aumentan. Esos contadores no detectan pérdidas antes de que el controlador entregue la trama a Linux.
- `Recv-Q` es cero en **1327/1360** muestras y `rmem_alloc` en **1307/1360**; hay picos breves de hasta **15 158 B** y **78 720 B**, pero no una cola sostenida entre TCP y la aplicación. Los `EAGAIN` del retorno oscilan mucho entre intervalos; coinciden con episodios de retención, pero no siguen una tendencia que explique la caída estable.
- `filin` consume aproximadamente **5 % de un núcleo** y `luftlift` cerca de **2–3 %** en los intervalos representativos. La presión CPU observada es baja. La presión de E/S suele ser pequeña, con episodios de alrededor de **2,4 s por cada 120 s**; las páginas sucias bajan de cerca de **98 MiB a 63 MiB**, el writeback instantáneo es pequeño y el grupo del servicio no registra límites ni OOM. El contador de escaneo directo aumenta **128 páginas** en toda la carga; no indica reclaim sostenido. Esto reduce el peso de una limitación de CPU/escritura local, aunque no equivale a un benchmark de almacenamiento bajo la misma carga.

## USB y controlador

El RTL8821CU está en `3-2`, identifica `0bda:c811` y negocia **USB High Speed de 480 Mb/s**. El límite nominal del bus supera ampliamente los **80 Mb/s** necesarios para 10 MB/s de archivo. En la lectura actual, `power/control=on` y `runtime_status=active`, así que el autosuspend USB no parece una explicación inmediata. El xHCI sigue atendiendo tráfico durante el ensayo, sin señal de saturación en los contadores disponibles.

Esto **no exonera** al USB, firmware ni `rtw88`: 480 Mb/s es la tasa de señalización del bus, no una medición del caudal AWDL; tampoco se registraron errores por URB ni el tiempo que cada paquete tardó en llegar desde el adaptador. El resultado de 200 Mb/s simétricos que el usuario midió con el adaptador en otro PC descarta un techo bruto de ese orden en aquella prueba de red convencional, pero no mide AWDL ni el camino de esta laptop.

No hay evidencia para subir prioridades, fijar afinidad de IRQ o alterar `irqbalance`: no se observa CPU saturada ni una cola local que lo justifique. Tampoco hay evidencia para elevar el búfer TCP o cambiar QUICKACK. El ensayo de ACK a 24 Mb/s mejoró dos transferencias cortas, pero la carga larga con esa variante quedó en 4,57 MB/s frente a 5,50 MB/s del control largo anterior; al no ser un A/B con condiciones idénticas, no es prueba de regresión ni de beneficio sostenido. Mantenerlo optativo y no declararlo perfil ganador.

## Límites de la reconstrucción

`radio.jsonl` contiene tres épocas de métricas con contadores `start_ms` reiniciados. Se eligió la época que solapa el intervalo del archivo parcial y cuyo reloj se alinea con `colas.jsonl`; sumar las épocas duplicaría ventanas y falsearía las tasas. La muestra activa cubre de 10:01:24 a 10:24:30 local. La traza no contiene temperatura numérica del iPhone, canal/MCS válido para la mayoría de las MPDU (muchas llegan sin señal radiotap), tasas TCP anunciadas por el teléfono, `cwnd`, RTT ni latencia por URB. Por tanto, no separa pacing del iPhone de pérdida/latencia anterior a TAP.

El registro del kernel consultado durante esta ventana no muestra reset USB ni error de transferencia. Los avisos `failed to get tx report from firmware` que aparecen en el journal consultado son posteriores al fin de este archivo; no deben atribuirse a la caída medida.

## Siguiente prueba con mayor poder de diagnóstico

No cambiar el perfil ni la prioridad del USB todavía. En la próxima recepción larga que ya esté prevista, lanzar el mismo clip de control de **546 691 545 bytes** desde el mismo teléfono inmediatamente después. Comparar el tramo central (15–75 s) con la referencia fría anterior y alinear tasa por segundo, huecos de 5–20 ms y >65 ms, Retry/MCS, bytes por MPDU, colas TCP, deltas xHCI/softirq y PSI.

- Si el clip corto también arranca lento justo después de la carga larga, el estado del teléfono o del camino radio/controlador gana peso; el host no muestra actualmente presión suficiente para explicar el cambio.
- Si arranca rápido, la carga larga, la lectura/exportación del video o un fenómeno temporal dentro de una conexión tienen más peso que un cuello de botella persistente de USB/NVMe.
- Si existe una segunda radio pasiva, capturar el mismo flujo y atribuir señal, ancho, MCS, Retry y ACK en paralelo. Es el modo directo de separar tráfico que el iPhone no envió de tráfico emitido pero perdido o demorado antes de `mon0`.

No repetir otra carga de 6 GB solo para esta prueba. No hacer cambios de prioridad o energía hasta que una medición muestre saturación o errores correlacionados.

## Fuentes locales

- [Diagnóstico de la carga larga anterior](diagnostico-largo.md)
- [Plan y ensayos de 10 MB/s](plan-10-mbs.md)
- [Informe de rendimiento sostenido](../reports/Rendimiento%20sostenido%20de%20Hytsidrop.md)
- [Semántica de `/rx-metrics`](../crates/filin-rs/RX-METRICS.md)
