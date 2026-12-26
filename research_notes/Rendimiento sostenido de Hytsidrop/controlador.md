# Controlador rtw88 para USB RTL8821cu en Linux

## Significado de "failed to get tx report from firmware"

El aviso `failed to get tx report from firmware` es generado por `rtw_tx_report_purge_timer()` en `drivers/net/wireless/realtek/rtw88/tx.c:181-191`. No indica pérdida de paquete ni fallo de transmisión.

** Flujo del informe de transmisión (TX report) :**

1. Cuando el driver envía un marco con la bandera `IEEE80211_TX_CTL_REQ_TX_STATUS`, llama a `rtw_tx_report_enable()` que:
   - Asigna un número de secuencia: `sn = (atomic_inc_return(&tx_report->sn) << 2) & 0xfc`
   - Fija `pkt_info->report = true`

2. El marco es encolado en `rtwusb->tx_queue[ep]` y enviado vía USB. En el controlador USB (`rtw_usb_write_port_tx_complete()` de `usb.c`), si la bandera está establecida, se llama a `rtw_tx_report_enqueue()` que:
   - Almacena el SN en los datos driver del skb
   - Encola el skb en `tx_report->queue`
   - Inicia un temporizador `purge_timer` con `RTW_TX_PROBE_TIMEOUT_LONG` (10 s para USB)

3. El firmware debe responder con un informe TX (a través de C2H), procesado por `rtw_tx_report_handle()`. Recorre la cola buscando un SN coincidente, descola el paquete y llama a `rtw_tx_report_tx_status()` para entregar el estado a mac80211.

4. Si el temporizador expira antes de recibir la respuesta del firmware, `rtw_tx_report_purge_timer()` registra el aviso y descola la cola. El aviso se dispara al purgar, **no al inicio** de la espera. Tres avisos fueron registrados durante el ensayo de 10 min en Fedora kernel 7.3.4-100.fc43 con firmware 24.11.0; el tráfico continuo puede retrasar la purga sin indicar pérdida de datos.

**No inferir pérdida de paquete a partir de este warning.** El aviso indica únicamente que el temporizador de sondeo expiró sin recibir confirmación del firmware; el marco pudo haber sido transmitido correctamente y la falta de informe no implica fallo de la trama en sí.

## Colas USB y agregación de transmisiones

El driver rtw88 USB gestiona las colas y la agregación de la siguiente manera:

**Colas de transmisión (`tx_queue[16]` en `rtw_usb.c`):**
- 16 colas AC/hiq para diferentes categorías de tráfico (VO, VI, BE, BK,mgmt, bcN, hi0, ...)
- `rtw_usb_tx_kick_off()` programa `rtwusb->tx_work` que llama a `rtw_usb_tx_handler()`
- `rtw_usb_tx_handler()` itera las colas y llama a `rtw_usb_tx_agg_skb()` para agregar paquetes

**Agregación de paquetes USB (`rtw_usb_tx_agg_skb()` en `usb.c:884-945`):**
- Agrupa múltiples skb en un solo URB USB para reducir la sobrecarga
- El límite de agregación está definido por `rtwdev->chip->usb_tx_agg_desc_num`
- Función `rtw_usb_fill_tx_checksum()` inserta el número de agregación en el descriptor de transmisión (W7)
- Después de la agregación, `rtw_usb_write_port()` envía el paquete agrupado; el completado `rtw_usb_write_port_tx_complete()` desempaqueta y, si corresponde, encola los informes TX

**Profundidad de cola RX (`RTW_USB_MAX_RXQ_LEN = 512` en `usb.c`):**
- La cola RX puede acumular hasta 512 paquetes antes de registrarse un aviso de desbordamiento
- `rtw_usb_rx_handler()` descola y procesa los paquetes, llamando a `rtw_rx_query_rx_desc()` para parsear el descriptor y el estado PHY

**Agregación RX (`rtw_usb_dynamic_rx_agg()` en `usb.c`):**
- Configura `REG_RXDMA_AGG_PG_TH` y habilita `BIT_RXDMA_AGG_EN`
- **Versión v1** (chips: 8822C, 8822B, 8821C, 8821A): tamaño umbral 0x5, tiempo 0x20 al activar; 0x0 y 0x1 al desactivar
- **Versión v2** (chips: 8821A, 8812A): depende de la velocidad USB — SUPER: tamaño 0x6, tiempo 0x1a; HIGH: tamaño 0x5, tiempo 0x20
- Chip 8723D no favorece agregación (comentario explícito en el código)

## Diferencias de versión y cambios documentados

**Variantes de chip y IDs:**
- `RTW_CHIP_TYPE_8821CU` (el caso de estudio): usa `rtw88_8821cu.ko`, depende de `rtw88_usb` y `rtw88_8821c`
- `RTW_CHIP_TYPE_8821C`: requiere cambio a USB 3 modo; soporta tanto v1 como v2 de agregación RX
- `RTW_CHIP_TYPE_8822B`, `RTW_CHIP_TYPE_8822C`: chips de gama alta, usan agregación v1
- `RTW_CHIP_TYPE_8814A`, `RTW_CHIP_TYPE_8812A`: chips antiguos, usan agregación v2

**Parámetro module `switch_usb_mode`:**
- `rtw_switch_usb_mode` (predeterminado: Y): cambia a modo USB 3 (SuperSpeed) cuando el bus es High Speed
- `module_param_named(switch_usb_mode, rtw_switch_usb_mode, bool, 0644)`
- `rtw_usb_switch_mode()` en `usb.c:2253-2319` verifica `REG_PAD_CTRL2` y `efuse` para determinar si el cambio es compatible
- Si el chip no soporta el cambio o el parámetro está desactivado, se queda en modo USB 2 (High Speed)

**Cambios de modo USB antiguos vs nuevos:**
- `rtw_usb_switch_mode_old()`: para chips 8812A/8814A, alterna `REG_HCI_OPT_CTRL` y `REG_SYS_SDIO_CTRL`, realiza desconexión USB
- `rtw_usb_switch_mode_new()`: para chips 8822B/8821C, escribe en `REG_PAD_CTRL2` para habilitar modo USB 3, establece `BIT_RSM_EN_V1`
- El código selecciona automáticamente el método según el ID del chip

**Informes TX y tiempo de espera:**
- `RTW_TX_PROBE_TIMEOUT_SHORT` (usado para PCIe) vs `RTW_TX_PROBE_TIMEOUT_LONG` (usado para USB, típicamente 10 s / `HZ * 10`)
- La diferencia refleja la mayor latencia de los controladores USB respecto a PCIe

**Referencias de kernel verificables:**
- `drivers/net/wireless/realtek/rtw88/usb.c` — colas, agregación, modo USB, rx handler
- `drivers/net/wireless/realtek/rtw88/tx.c` — enable/purge/handle de TX report
- `drivers/net/wireless/realtek/rtw88/main.c` — `query_phy_status`, configuración DMA
- `include/uapi/linux/rtw88.h` — definiciones de descriptores (W0-W9, bits de reporte, BW, agg_factor)

## Versión instalada y configuración de prueba

- **Kernel:** 7.3.4-100.fc43.x86_64 (Fedora 43)
- **Controlador:** rtw88_8821cu (v7.3.4, módulo `rtw88_8821cu.ko.xz`)
- **Firmware:** `24.11.0` (ubicado en `/usr/lib/firmware/rtw88/`)
- **Interfaz:** `wlp3s0f4u2`, USB 480 Mb/s (High Speed)
- **Parámetro activado:** `switch_usb_mode = Y` (cambiar a modo USB 3 si el hardware lo permite; en este hardware no aplica ya que es USB 2.0)
- **Sin cambios de parámetro de módulo adicionales** fueron aplicados durante la investigación

## Hallazgos y brechas

1. El aviso `failed to get tx report from firmware` es un aviso de purga de temporizador, **no** un indicador de fallo de transmisión. Ocurren típicamente cuando el tráfico USB es sostenido y el firmware no responde al sondeo dentro del timeout largo (10 s para USB).

2. La agregación USB (`rtw_usb_tx_agg_skb`) agrupa marcos en un solo URB para reducir la sobrecarga del bus a 480 Mb/s, pero el límite `usb_tx_agg_desc_num` varía por chip. Para 8821C el valor está definido en la tabla `chip_info`; no se modificó durante este ensayo.

3. La agregación RX (`rtw_usb_dynamic_rx_agg`) usa umbrales diferentes según la versión v1/v2 y la velocidad USB. En modo High Speed (USB 2.0, el caso de 8821cu) la versión v2 usa umbral 0x5 y timeout 0x20 al activar.

4. No se encontraron cambios de comportamiento entre versiones de kernel 6.x y 7.x específicamente para el 8821cu más allá de ajustes de umbral y parámetros de modo USB. La estructura de colas y el flujo de informe TX se mantienen consistentes.

5. **Brecha:** No hay una fuente pública que correlacione la frecuencia del aviso `failed to get tx report from firmware` con pérdida real de paquetes o degradación de rendimiento sostenido en la ruta AirDrop/AWDL. Los tres avisos observados durante 10 min de tráfico no se asociaron a descartes de interfaz, colas qdisc ni errores de radio (`tap_rx_full=0`, `awdl0 q_backlog=0`).
