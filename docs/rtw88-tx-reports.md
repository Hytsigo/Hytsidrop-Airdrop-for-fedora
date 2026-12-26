# Informes TX de rtw88 en el ensayo del 25 de diciembre de 2026

**Decisión:** el `rtw88_core` instalado usa 500 ms de espera para informes TX en la RTL8821CU. Los 92 avisos de una ventana de 108,210 s describen purgas de la cola de informes, no pérdida de paquetes ni prueba de que la transferencia empezara en ese instante. Se añade un analizador offline de recuentos y un parche candidato para evaluar 2500 ms en USB; el parche no se aplicó, compiló ni probó en el equipo.

## Evidencia del equipo

El kernel es `7.3.4-100.fc43.x86_64`. El aviso textual es `failed to get tx report from firmware`. Las líneas del journal identifican `rtw88_8821cu` en USB; `rtw88_8821ce` en PCI no aparece en los avisos de la prueba.

Se extrajo `rtw88_core.ko.xz` del módulo instalado a `/tmp/rtw88_core.ko` y se desensambló `rtw_tx_report_enqueue`. El valor por defecto es `0x1f4` (500 ms). Solo se cambia a `0x9c4` (2500 ms) si `chip->id` vale 2 y `hci.type` vale 1; en `main.h` esos valores son `RTW_CHIP_TYPE_8723D` y `RTW_HCI_TYPE_USB`. La RTL8821C tiene el identificador 3, por lo que sigue en 500 ms. Las fuentes de `target/diagnostico/fedora-7.3.4/build/drivers/net/wireless/realtek/rtw88/tx.{c,h}` coinciden con el binario. `target/diagnostico/kernel/tx.c`, con constantes corta/larga para PCIe y no PCIe, no es el código que corresponde al módulo cargado.

## Significado del aviso

- `ieee80211_monitor_start_xmit` solicita estado para las tramas inyectadas. `rtw_tx_report_enable` asigna un SN de seis bits y marca la petición; USB encola el SKB en `tx_report->queue` y arma `purge_timer` con el timeout correspondiente.
- Al llegar `C2H_CCX_TX_RPT`/`C2H_CCX_RPT`, el controlador procesa el informe mediante `rtw_tx_report_handle`. Si el temporizador vence con la cola aún no vacía, `rtw_tx_report_purge_timer` purga los SKB y registra el aviso.
- Por tanto, el instante del aviso es el de la purga, no el inicio de la espera ni el momento en que el firmware dejó de responder. El mensaje tampoco cuenta por sí solo paquetes perdidos. Un informe ausente no implica por sí solo que el archivo se corrompa.

## Recuentos reproducibles

La base de la prueba anterior, 11:24:54–11:27:45, tiene 0 avisos. En la sesión del 25 de diciembre, el analizador da:

| Ventana inclusiva (`-05:00`) | Duración | Avisos | Avisos/min | Reparto por dispositivo |
| --- | ---: | ---: | ---: | --- |
| 17:09:06–17:13:34 | 268 s | 160 | 35,821 | 160 USB RTL8821CU; 0 PCI; 0 otros |
| 17:10:16–17:12:04.210 | 108,210 s | 92 | 51,012 | 92 USB RTL8821CU; 0 PCI; 0 otros |
| 11:24:54–11:27:45 | 171 s | 0 | 0,000 | 0 en todas las clases |

En la primera ventana, los cubos de 60 s desde 17:09:06 contienen 15, 20, 75, 45 y 5 avisos; el último cubo dura solo los 28 s finales. El primero es 17:09:08.654185 y el último 17:13:18.965178. En la ventana de 108,210 s, los dos cubos contienen 32 y 60 avisos; el primero es 17:10:22.422160 y el último 17:12:03.846141.

Los 92 avisos de la ventana de 108,210 s coinciden numéricamente con el recuento reportado para la transferencia, pero la correspondencia temporal no está demostrada. Además, los bordes de esa ventana caen en huecos sin avisos, de modo que variar un poco el límite no cambia el total. Los logs del emisor, el inicio real de la transferencia y las métricas de 32 MiB/108,210 s/HTTP 200 no están en el journal consultado, donde solo consta `POST /Discover` del servicio.

## Herramienta offline

`tools/rtw88_reports.py` usa solo la biblioteca estándar. Lee `journalctl -k` o un journal guardado y devuelve JSON con ventana, total, tasa, clases, primeros/últimos instantes, cubos y limitaciones. No modifica el journal. Solo incluye avisos con instante ISO 8601 al inicio y zona horaria; los que no tienen instante se informan aparte y no entran en tasas ni cubos.

```sh
python3 -B tools/rtw88_reports.py \
  --desde '2026-12-25T17:10:16-05:00' \
  --hasta '2026-12-25T17:12:04.210-05:00'

python3 -B -m unittest tools.test_rtw88_reports -v
```

Para comparar dos journals guardados se usan `--entrada ARCHIVO --linea-base ARCHIVO` con sus ventanas; sin archivo base, `--linea-base-desde`/`--linea-base-hasta` consultan el journal en esa ventana. La comparación devuelve deltas de recuentos y tasas, no una atribución causal. Las clases se deducen del nombre `rtw88_*`; el JSON no incluye líneas crudas, rutas USB/PCI, BDF ni MAC, y los errores de entrada o journal son genéricos.

## Parche candidato

`patches/rtw88-tx-report-2500ms-nonpci.patch` recoge el cambio remitido a linux-wireless por Ping-Ke Shih, commit `bbd4f8e9217162a79cd0b016b646b3afcbbf7629`, publicado en el [árbol de OpenWrt](https://github.com/openwrt/openwrt/blob/main/package/kernel/mac80211/patches/rtl/001-wifi-rtw88-TX-report-with-long-timeout-for-non-PCIE-devices.patch): usar 500 ms en PCIe y 2500 ms en USB/SDIO en lugar de mantener una excepción por chip. Sustituye la condición especial de la RTL8723D por la distinción de bus. Pasa `git apply --check` sobre las fuentes Fedora 7.3.4 extraídas.

No se aplicó al sistema ni se compiló o cargó. Aumentar el timeout puede reducir purgas prematuras y también aumentar el tiempo que los SKB permanecen en la cola; no se sabe aún cómo afecta a memoria, latencia, caudal o integridad en este equipo. Reducir el número de avisos no sería por sí solo una mejora: habría que repetir la transferencia con el mismo tráfico y comparar integridad, tasa, avisos y consumo de memoria, con vuelta atrás disponible. Esta línea de trabajo no hizo cambios de radio, red ni módulos.
