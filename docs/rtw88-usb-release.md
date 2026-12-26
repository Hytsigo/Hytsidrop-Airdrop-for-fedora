# BA HT40: retirar el SKB en el completado USB

La [pasada HT40](rtw88-ba-tx.md) tuvo 24 553 SKB en la cola de informes, 3 356 purgados y 59 870 intentos bloqueados. Hay una vía concreta de contrapresión **indirecta** aunque el driver no cobre créditos TXQ por informe. Falta medir qué parte de los bloqueos reales explica. La referencia sin estación también inyecta por monitor; la diferencia entre las dos tasas no aísla el efecto de los informes.

## Recorrido en las fuentes locales 7.3.4

1. En el tar del SRPM, `net/packet/af_packet.c:packet_alloc_skb` usa `sock_alloc_send_pskb`. En `net/core/sock.c` este último exige `sk_wmem_alloc_get(sk) < sk_sndbuf`; sin espacio y en modo no bloqueante devuelve `-EAGAIN`. `skb_set_owner_w` carga `truesize` y asigna `sock_wfree` para el socket normal. Si llega con ese propietario al callback, retener el SKB también prolonga la carga al socket. Una copia, cambio de propietario o destructor distinto puede romper esta relación; de ahí la medida en el callback.
2. `net/mac80211/tx.c:ieee80211_monitor_start_xmit` solicita estado TX. La cola FQ tiene límites de paquetes y memoria, pero `rtw88/tx.c:__rtw_tx_work` toma la profundidad actual y llama a `ieee80211_tx_dequeue` para ese lote; no espera un C2H para extraer el siguiente. El driver no anuncia AQL en estas fuentes. La ventana BA de 64 es distinta del espacio de 64 SN del firmware.
3. `usb.c:rtw_usb_tx_handler` procesa hasta 200 iteraciones por endpoint y trabajo, hasta tres descriptores por URB en 8821CU. El pico previo de endpoint de 11 no sugiere saturación de ese presupuesto. El empaquetado copia datos pero conserva los originales en `tx_ack_queue`. Al completar, `REQ_TX_STATUS` lleva el original a `rtw_tx_report_enqueue`; cada alta rearma el temporizador común de 500 ms. La purga carece de plazo por SKB. C2H busca la primera coincidencia de SN y entrega a mac80211 por `ieee80211_tx_status_irqsafe`; puede haber otra espera hasta la liberación.
4. `SPE_RPT` y `SW_DEFINE` piden y etiquetan el informe; son independientes de `AGG_EN`, de la política QoS ACK y de la selección de tasa. `rtw8821c.c` programa límites BAR/RA y `coex.c` puede variar `REG_RETRY_LIMIT`; el descriptor observado no permite contar reintentos. Esta variante mantiene los reintentos, el fallback y la política de ACK de la trama. USB correcto no confirma recepción RF.

## Contrato del parche incremental

[Parche](../patches/rtw88-awdl-ba-usb-release.patch) después de `rtw88-awdl-ba-tx-probe` y `rtw88-awdl-ba-ht40-mcs7`. El parámetro de core `awdl_ba_usb_release` es de solo lectura y vale `N` por defecto. Para seleccionar requiere `awdl_ba_probe=1`, `awdl_ba_ht40_mcs7=1` y `awdl_ba_usb_release=1`. Hereda todos los filtros HT40: 8821C USB, inyección AWDL QoS TID 3, par autorizado, BA operativo, canal y capacidades válidos. Excluye NO_ACK, estado privado/IDR, marcas de tiempo TX y sockets que piden estado Wi-Fi. Solo actúa sobre solicitudes de estado de la TXQ seleccionada.

Se decide antes de asignar SN. El SKB seleccionado conserva `REQ_TX_STATUS` pero sale sin `SPE_RPT` ni SN y lleva una marca individual en los datos privados USB. Sin esa separación, la rama USB ordinaria sin solicitud de estado marcaría ACK incluso sin evidencia RF. El callback usa `ieee80211_free_txskb` tanto en éxito como en error, una sola vez y sin esperar C2H. `status.c` procesa esta retirada como descarte local a efectos de estado: se pierde el feedback por MPDU, incluida la copia de estado para monitor. La liberación efectiva puede diferirse desde IRQ. Los fallos de submit siguen la purga original. El cambio no limita la cola global de informes de otros tráficos.

En `rtw88_awdl_ba_tx`, comparar deltas después de drenar:

- `usb_sock_owned`, `usb_sock_truesize`: cantidad y suma acumulada de `truesize` de originales AWDL con solicitud de estado, `sk` y `sock_wfree` en USB, en control y variante. No son bytes simultáneos ni exclusivos de la selección. Un valor cero debilita la hipótesis de presión sobre ese socket.
- `usb_release_selected`: enviados a la ruta sin informe. `usb_released` cuenta retirados en URB correcta; `usb_release_err`, en URB corta o fallida. Sin errores ni descartes, `usb_release_selected = usb_released`, `desc = spe_rpt + usb_release_selected` si todos pedían estado, y `report_queued = spe_rpt`. Los descartes antes del callback pueden romper los balances.
- Contrastar `would_block`, esperas, integridad y caudal útil. Menos informes es consecuencia directa del diseño y no demuestra mayor velocidad. La retirada anticipada puede desplazar presión hacia USB o firmware y reducir visibilidad de pérdidas.

## Compilación y verificación sin hardware

```sh
bash tools/build_rtw88_usb_release.sh
python3 tools/check_rtw88_usb_release.py
```

Usan `target/diagnostico/{ampdu-driver/linux-7.3.4,ba-experiment/observe,fedora-7.3.4/devel}`. La salida `target/diagnostico/rtw88-usb-release` mantiene la estructura de `rtw88-ba-ht40`. Ambos comandos aceptan el mismo nombre alternativo `rtw88-usb-release-otro` para repetir sin sobrescribir. El símbolo privado `rtw_core_init_awdl_ba_usb_release` separa el nuevo ABI de bus. Usar el conjunto completo de la misma compilación; control con el parámetro desactivado, reversión completa con el conjunto anterior. La herramienta no instala módulos.

Resultado local: Kbuild 7.3.4-100.fc43.x86_64 completó mac80211 y rtw88 (sin BTF por falta de vmlinux). Verificados símbolo core/USB y aplicación inversa. El comprobador extrae el C de selección, marca y rama de callback, simula las dependencias y pasó 3 072 combinaciones, incluidas URB corta y fallida. Con los conteos históricos y suponiendo que los 24 552 HT40 cumplen los filtros adicionales, el C simulado pidió 24 553 informes en control y uno en variante. No se ejecutó el kernel experimental ni se midieron MB/s.

## Ensayo BA desde el perfil rápido de HT40

El 26 de diciembre se incorporó `--from-fast` para iniciar una sesión BA separada sin reinstalar el antiguo montaje 99-ht-check. La base en ejecución requiere single-ack, retención por tiempo, 149/HT40+, MTU 3900 y selector en reposo. El perfil rápido de referencia con notificaciones del selector se compiló en el commit `c857ec5`. El binario del ensayo BA se compila aparte y se monta temporalmente en el servicio. Los controles siguientes comprueban el equipo y los módulos sin iniciar una negociación ni hacer envíos.

```bash
cargo build --release --locked --offline -p filin-rs
base=(--from-fast --rtw88-probe --ht40-mcs7)
sudo bash tools/ensayo_ba.sh check "${base[@]}" --usb-control
sudo bash tools/ensayo_ba.sh check "${base[@]}" --usb-release
sudo bash tools/ensayo_ba.sh check "${base[@]}" --usb-release --ba-refill
```

Los tres controles pasaron en Fedora 43. Para una medición física, el [procedimiento BA](ba-tx-resultado.md) requiere el pin, la evidencia del par y la unidad temporal con restauración. Usar los mismos argumentos en run tras el UID y el pin. El ensayo interrumpe ambas radios mientras cambia la pila. Mantener la misma muestra y comparar primero control y retirada USB. Solo después aislar el efecto del temporizador. La negociación sigue en mac80211 y la retirada temprana solo se aplica si la estación y TID 3 reúnen las condiciones del controlador.

El perfil temporal borra los comandos de inicio y parada de la USB rápida en la unidad de prueba. Al volver, se retiran el montaje y la pila BA, se comprueba la unidad de referencia y se aparta el directorio de ensayo en `/run/hytsidrop-ba-restore-fast` para que el cargador pueda iniciar la USB rápida. Se conservan ahí los datos de recuperación hasta verificar huellas, parámetros, enlace, monitor, selector, perfil de pares y ruta. Si la última fase falla, `sudo bash tools/ensayo_ba.sh restore` la reintenta. Se probó esta fase con dobles de prueba y se ensayaron fallos parciales de carga. La recuperación real desde BA con el perfil nuevo sigue pendiente.

### Lotes de hasta diez tramas QoS

Comparar `sudo bash tools/ensayo_ba.sh check --from-fast --rtw88-probe --ht40-mcs7 --usb-release` con el mismo comando más `--ba-batch10`. Para la medición seguir el procedimiento físico anterior con los mismos argumentos en `run`. La variante usa `sendmmsg` sin esperar a llenar el lote, solo para segmentos TCP grandes consecutivos del mismo flujo. Si el socket admite un prefijo, el resto sigue en orden. El límite de 32 tramas por vuelta se mantiene.

En `ba_qos_total`, `batch_calls` cuenta llamadas de varias tramas y `batch_accepted[k]` las que admitieron k datagramas (0 vuelve a la vía individual). La aceptación por Linux no indica cuántos MPDU agrupó la radio. Para comprobarlo se necesita observar agregados y Block Ack del TID 3 por aire. Comparar también el tiempo hasta HTTP 200 y las retransmisiones con la misma muestra.

### Reposición de la cola QoS

Con `--usb-release --ba-refill`, filin limita la espera de poll a 1 ms en los primeros 2 ms de saturación y a 2 ms hasta los 10 ms. Después retoma el plazo normal. Solo se activa ante EAGAIN del par vinculado en la ruta QoS. No despierta la cola por falta de disponibilidad AWDL ni solicita POLLOUT adicional. El nuevo intento vuelve a comprobar la disponibilidad. El algoritmo no cambia el tamaño BA negociado, la secuencia ni la política de ACK.

`bash tools/bench_filin_queue.sh` ejercitó 98 304 tramas de datos individuales en veth con orden y contenido comprobados y cero descartes. Con monitor silencioso, espera de control de 4 ms y búfer efectivo de 64 KiB, el control dio 11,057 y 11,039 MB/s. El temporizador dio 13,735 en ambas pasadas. Frente al prototipo de 250 µs se redujeron los EAGAIN de 3052 y 3029 a 783 y 781. Con POLLOUT o 192 KiB la prueba ya rondaba 13,735 MB/s. El temporizador queda desactivado por defecto porque añade reintentos y solo mostró ventaja frente a la espera larga con cola pequeña. La prueba virtual no negocia BA ni mide A-MPDU por aire o rendimiento del teléfono.
