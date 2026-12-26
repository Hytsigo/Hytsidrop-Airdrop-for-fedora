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
