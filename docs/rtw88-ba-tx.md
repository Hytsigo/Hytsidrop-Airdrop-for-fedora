# RTL8821CU: sonda TX BA para PC → iPhone 14 estándar

**Resultado físico: HT40 MCS7 se seleccionó en los descriptores con BA operativo; no se observó una mejora de caudal en esta pasada.** La variante completó `/Upload` a 0,327 MB/s frente a 0,343 MB/s del control previo. Ambas ejecuciones registraron restauración correcta. Sin `--ht40-mcs7`, `--rtw88-probe` solo observa: no cambia `AGG_EN`, tasa, reintentos, solicitudes de informe, timeout ni tratamiento de errores.

## Ensayo físico: HT40 MCS7 + BA, iPhone 14 estándar

Fuente: `journalctl --no-pager -o cat _SYSTEMD_INVOCATION_ID=9f474e28cb0641f9b6472e590835a369`. Registra `awdl_ba_ht40_mcs7=Y`, `ALTA OK`, las dos instantáneas de `phy61`, la traza BA y «Restauración terminada; sin cambios persistentes». El resultado del emisor, separado de ese journal, fue `/Upload` HTTP 200, **33 554 432 bytes de archivo (32 MiB) en 102,753 s**: 0,327 MB/s (2,61 Mbit/s). Frente a los 97,920 s del control sin POLLOUT, son 4,833 s más (~4,7 % menos caudal). Una pasada por modo no permite atribuir la diferencia al cambio de tasa.

| Capa | Evidencia de la variante |
|---|---|
| Selección real del descriptor | Los 24 553 candidatos salieron por TXQ con estación y QSEL 3. Uno quedó fuera por `ht40_skip_ba`; no hubo exclusiones por canal, capacidades o tasa. `ht40_selected=ht40_desc_ok=24 552`, `ht40_desc_mismatch=0`. Los 24 552 coinciden con `ampdu_flag`, `agg_en` y `use_rate`: la sonda verificó QSEL 3, `AGG_EN=1`, `USE_RATE=1`, MCS7/40 MHz, GI largo y fallback permitido (`no_fallback=0`). Los histogramas `desc_rate_0x13` y `desc_bw_1` cuentan 24 553 cada uno, incluido el descriptor excluido por BA; esos valores nominales por sí solos no demuestran selección. `desc_ok` confirma la petición escrita al firmware, no la modulación efectiva por aire. |
| TX BA | La traza monotónica del TID 3 enlaza `bound`, `driver_start`, petición ADDBA, respuesta con estado 0 y ventana 64, y transición `operational` unos 10,3 ms después de `api_start_tx_ba_session`. La acción operativa registra `buf_size 64` y `amsdu 1`; después consta `stop` en la secuencia de restauración. Esto acredita el acuerdo TX y la habilitación en el controlador; ni la ventana 64 ni `AGG_EN` dan el tamaño real de los A-MPDU o el bitmap BA del receptor. |
| USB | 24 553 SKB completados correctamente, sin errores de envío ni completado. El histograma da 22 619 URB de un descriptor, 644 de dos y 297 de tres; el pico de endpoint fue 11. El agrupamiento USB no mide agregación por aire. |
| Informes TX | 24 553 encolados = 21 197 atribuidos como `report_ok` + 0 `report_fail` + 3 356 SKB purgados (13,7 %; control ~13,0 %). En todo el PHY, `phy_report_collisions` pasó de 18 a 9 266 (**+9 248**, frente a +9 095 en el control); `phy_report_purges` de 1 a 136 (+135 eventos, no SKB), `phy_report_depth` de 2 a 0 y `phy_report_peak` de 63 a 67. `phy_report_unmatched` quedó en 0. La colisión es reutilización de un SN de seis bits ya pendiente en la cola compartida; la primera coincidencia puede atribuir el C2H al SKB equivocado aunque no haya informes sin coincidencia. Estos contadores no miden colisiones RF ni prueban que las purgas frenaran el upload. |
| Filin | 59 870 intentos `would_block` (~2,44 por trama preparada); las 24 553 tramas terminaron aceptadas, sin `dropped` ni `unfinished`. En 202,7 s de observación, la espera acumulada fue 53,28 s por `would_block` y 45,01 s por la compuerta AWDL. Hubo menos intentos bloqueados que en el control, pero más tiempo acumulado de bloqueo. Esos totales no son un desglose de los 102,753 s del upload. |

### Siguiente mejora: medir los informes sin ambigüedad y contrastar con el aire

Mantener por ahora el fallback, las solicitudes de informe y los 500 ms. El [diagnóstico optativo de SN](#diagnóstico-optativo-de-sn-e-informes-tx) mide la multiplicidad pendiente y separa los C2H con solapamiento observado antes de estimar latencias. Subir el timeout con el mismo espacio de 64 SN puede retener más SKB y aumentar el solapamiento; ver menos purgas no demostraría que mejoró el caudal.

Para el siguiente ensayo físico, alternar y repetir control y variante en las mismas condiciones, con marcas de inicio/fin del upload para correlacionar TCP, pausas de filin e informes. Una segunda radio que pueda seguir el canal del ensayo permitiría verificar MCS/ancho/GI efectivos, referencias y tamaño de A-MPDU, reintentos y bitmap BA. Si los informes no ambiguos llegan tarde, habrá base para ensayar otro timeout por separado; si la captura muestra agregados pequeños o muchos reintentos, conviene investigar primero esas limitaciones. El criterio de mejora es caudal del archivo reproducible con HTTP 200, integridad y restauración, no solo mejores contadores.

## Control físico: iPhone 14 estándar, sin HT40 forzado ni POLLOUT

Fuente de los contadores y la restauración: `journalctl _SYSTEMD_INVOCATION_ID=cc4b303178c0489196b466ce85884d7d -o cat`. El resultado reportado por el emisor (no incluido en esa salida del journal) fue `/Upload` HTTP 200, `33556712/33556712`, `elapsed=97.920s`, `file_bytes=33554432`: 32 MiB de archivo a ~0,343 MB/s (2,74 Mbit/s). El journal registra alta IBSS correcta y termina con «Restauración terminada; sin cambios persistentes».

| Capa | Resultado y alcance |
|---|---|
| TX BA y descriptor | La traza de TID 3 registra respuesta ADDBA con estado 0, ventana 64, fase `operational` y parada en la restauración. Los 24 548 descriptores pasaron por TXQ con estación y `qsel_tid3`; 24 547 tenían `ampdu_flag` y `agg_en`. Eso confirma que el controlador habilitó agregación en casi todos esos descriptores, no cuántos A-MPDU se emitieron, su tamaño ni qué MPDU confirmó el iPhone. Todos los descriptores llevaban `0x13`/40 MHz nominales, con `use_rate=0` y `no_fallback=0`; la última muestra RA de 135 Mbit/s (MCS7/40 MHz) no es una medición por trama. |
| USB e informes TX | 24 548 completados USB correctos, sin errores de envío ni de completado; eso acredita el paso por USB, no la entrega por aire. Se encolaron 24 548 solicitudes de informe: 21 349 atribuidas como `report_ok`, 0 como `report_fail` y 3 199 SKB purgados (~13 %). `phy_report_collisions` pasó de 17 a 9 112 (**+9 095**): al encolar, el SN de 6 bits ya estaba pendiente en la cola compartida del PHY. La coincidencia por primer SN hace ambigua la atribución incluso con `phy_report_unmatched=0`. Las 142 purgas no vacías son eventos de todo el PHY; al tomar la última muestra aún había 54 entradas de ese ámbito. Ni las colisiones de SN ni las purgas cuentan pérdidas RF o prueban que los informes frenaran el envío. |
| Filin y socket | Los 65 570 errores fueron `would_block`: intentos que el socket no pudo aceptar en ese momento (~2,67 por trama preparada, con reintentos repetidos). Las 24 548 tramas (36 673 724 bytes de inyección) acabaron aceptadas, con `dropped=0` y `unfinished=0`. La espera acumulada fue 50,28 s por `would_block` y 44,35 s por compuerta AWDL, en una ventana de filin de 199,2 s; esos totales no son un desglose de los 97,920 s del upload. El contador muestra contrapresión local, no retransmisiones por aire ni su causa aguas abajo. |

**Referencia para los A/B:** 0,343 MB/s con la sonda, 0,326 MB/s con POLLOUT QoS y 0,327 MB/s con HT40 MCS7. Cada variante se compara por separado con el control sin POLLOUT ni HT40 forzado.

## Qué explica el código, y qué falta comprobar

- En `f7e4c52071dc4f99be4fdc966260d299` (25 dic, 18:42:18–18:45 Colombia), la traza confirmó TX BA operativo para TID 3 hasta la restauración. Filin contó 14 616 `prepared`, 14 616 `socket_accepted`, 40 079 `send_errors` (incluyen intentos repetidos) y 0 `dropped` propios. El TCP confirmó 19 826 512 bytes en 52,68 s antes de `BrokenPipe`; no hubo éxito final de `/Upload`. Los 57 avisos del USB son purgas, no paquetes perdidos ni prueba de la causa del cierre.
- `ba_data()` inyecta QoS TID 3 con ACK y secuencia del kernel, sin petición radiotap de HT40 MCS7. `ieee80211_monitor_start_xmit()` solicita estado TX y puede resolver la VIF IBSS por TA; `ieee80211_tx_prepare()` y `ieee80211_get_txq()` resuelven la estación por RA y encolan por TID. El `mac80211` experimental valida par, BSSID, QoS y secuencia al sacar el skb de esa TXQ. En `rtw88`, `TX_OPERATIONAL` pone `RTW_TXQ_AMPDU`; `rtw_txq_check_agg()` copia esa opción al skb y `rtw_tx_data_pkt_info_update()` solo deriva `AGG_EN`, densidad y límite si recibe `sta` y `IEEE80211_TX_CTL_AMPDU`. Esto describe lo esperado para cada skb, no acredita qué salió por aire.
- Con estación HT, `DATARATE` nominal es MCS7 en la 8821CU (1SS); `DATA_BW` y `RATE_ID` se derivan del estado de esa estación. Sin `USE_RATE` el firmware puede elegir otra tasa. El alta v3 inicializa las capacidades y ancho de la estación a partir de la capacidad HT observada y del canal IBSS. La tasa devuelta por `iw ... station get` es la última muestra RA del MACID, no la de cada MPDU. La referencia sin estación (~3,22 MB/s) usó el override HT40 MCS7 del [parche de tasas](../patches/rtw8821cu-injected-ofdm24-ofdm54-ht40-mcs7.patch) con `USE_RATE=1`, no TX BA; ese override exige `!sta`. Cambiaron la ruta, la tasa seleccionada y la forma de las tramas: el caudal anterior no aísla el efecto de BA.
- USB empaqueta hasta tres descriptores por URB en este chip, independientemente de A-MPDU. Al completar USB, stock encola las peticiones de estado incluso si `urb->status` falló. `SPE_RPT` se etiqueta con 6 bits efectivos; C2H toma la primera coincidencia de SN y puede llegar antes de que el skb esté en la cola. La cola retiene SKB pero no es una compuerta de créditos para TXQ, USB ni el socket; cada nuevo encolado rearma el temporizador compartido de 500 ms. Reutilización de SN, C2H temprano/tardío y coste de memoria/recorrido son hipótesis medibles. Subir a 2500 ms dejaría más tiempo para los reportes y podría aumentar la retención y el solapamiento. No se aplica ese cambio ni se suprimen solicitudes.

## Contadores e interpretación

El [parche](../patches/rtw88-awdl-ba-tx-probe.patch) selecciona USB + 8821C e inyección unicast QoS TID 3, 5 GHz, sin DS y con BSSID AWDL. La sonda es por PHY y no imprime direcciones ni tramas. `awdl_ba_probe` es de solo lectura y vale `N` por defecto. El fichero `ieee80211/phyN/rtw88_awdl_ba_tx` en debugfs requiere root y cuenta desde que se registra el dispositivo. Cada instantánea no es atómica entre campos; comparar deltas, preferentemente tras drenar.

| Indicador | Lectura |
|---|---|
| `prepared`, `from_txq`, `with_sta`, `ampdu_flag`, `desc`, `agg_en`, `qsel_tid3` | Separan aceptación AF_PACKET, entrada al controlador, TXQ/estación y bits escritos al descriptor. `agg_en` no confirma PPDU ni BA por aire. |
| `desc_rate_*`, `desc_bw_*`, `use_rate`, `no_fallback`, `spe_rpt` | Histograma de código Realtek (`0x13` = HT MCS7; ancho `0` = 20, `1` = 40), USE_RATE, fallback desactivado y solicitud C2H. Contrastar con RA y captura pasiva independiente para tasa efectiva. |
| `usb_ep_peak`, `usb_submit_err`, `usb_complete_ok/err`, `usb_ok_batch_1..3` | Pico del endpoint al encolar una trama de la sonda (incluye otros SKB de ese endpoint). Errores y completados cuentan SKB de la sonda; el histograma cuenta URB correctas con al menos un SKB de la sonda, por descriptores totales. Una URB corta se cuenta como error. `desc` menos los resultados USB al drenar orienta a pendientes/descartes previos al callback, no a pérdida por aire. |
| `report_queued`, `report_ok/fail`, `report_purged`; `phy_report_*` | Resultados atribuidos por primera coincidencia de SN. Los campos `phy_` incluyen todo el dispositivo: profundidad actual y pico, colisiones al encolar SN ya pendiente, C2H sin coincidencia y purgas no vacías. No miden colisiones entre URB aún pendientes ni identifican por qué no se encontró un SN. Un SN ambiguo impide interpretar `report_ok` como confirmación individual. |

Si `AGG_EN` acompaña a BA operativo, buscar referencias A-MPDU, MCS/ancho, reintentos y bitmap BA del iPhone en la segunda radio. Si el pico USB crece o aparecen errores de envío/completado, investigar el bus antes de cambiar el timeout C2H. Si hay USB correcto con colisiones/purgas, priorizar la identificación y ciclo de vida de informes. Si reportes y USB se comportan bien pero la tasa por aire cae, diseñar entonces un control de tasa sobre el mismo tráfico BA. Comparar también progreso TCP, integridad y HTTP final. Usar el mismo archivo, binario filin, canal, adaptador y posición; repetir referencia y sonda según [el procedimiento de BA](ba-tx-resultado.md#siguiente-ensayo).

## Compilación y ejecución

Desde la raíz: usar el SRPM local y una copia del árbol `observe` de [mac80211 BA](ba-tx-resultado.md#siguiente-ensayo). Estos dos artefactos se usan juntos para todos los modos `--rtw88-probe`, incluido el control. El modo sin sonda sigue utilizando el artefacto `observe` original.

```bash
fedora=$PWD/target/diagnostico/fedora-7.3.4
base=$PWD/target/diagnostico/rtw88-ba-ht40
tree=$base/rtw88
rel=drivers/net/wireless/realtek/rtw88
devel=$fedora/devel/usr/src/kernels/7.3.4-100.fc43.x86_64
mkdir -- "$base" "$tree" &&
cp -a target/diagnostico/ba-experiment/observe "$base/mac80211" &&
tar -xJf "$fedora/source/linux-7.3.4.tar.xz" -C "$tree" --strip-components=1 "linux-7.3.4/$rel" &&
git apply --check --whitespace=error --directory="${base#"$PWD/"}/mac80211" patches/mac80211-awdl-ba-rtw88-ht40.patch &&
git apply --whitespace=error --directory="${base#"$PWD/"}/mac80211" patches/mac80211-awdl-ba-rtw88-ht40.patch &&
git apply --check --whitespace=error --directory="${tree#"$PWD/"}" patches/rtw88-awdl-ba-tx-probe.patch &&
git apply --whitespace=error --directory="${tree#"$PWD/"}" patches/rtw88-awdl-ba-tx-probe.patch &&
git apply --check --whitespace=error --directory="${tree#"$PWD/"}" patches/rtw88-awdl-ba-ht40-mcs7.patch &&
git apply --whitespace=error --directory="${tree#"$PWD/"}" patches/rtw88-awdl-ba-ht40-mcs7.patch &&
make -C "$devel" M="$base/mac80211/net/mac80211" -j8 modules &&
awk -F '\t' '$2 == "ieee80211_awdl_ba_txq_operational" {print; found=1} END {exit !found}' \
  "$base/mac80211/net/mac80211/Module.symvers" > "$base/mac80211-awdl-private.symvers" &&
make -C "$devel" M="$tree/$rel" KBUILD_EXTRA_SYMBOLS="$base/mac80211-awdl-private.symvers" -j8 modules
```

### Diagnóstico optativo de SN e informes TX

`awdl_ba_report_diag` es un parámetro del core, de solo lectura y `N` por defecto. Solo tiene efecto junto con `awdl_ba_probe=1`, en RTL8821C USB con debugfs. Los comandos de ensayo existentes no lo habilitan. Cuando se habilite expresamente con `awdl_ba_report_diag=1`, el mismo `rtw88_awdl_ba_tx` añade las siguientes claves por PHY. Incluyen **todo el tráfico con informe TX en la cola del dispositivo**, no solo las tramas AWDL:

| Clave | Qué cuenta |
|---|---|
| `phy_report_enq_mult_1` … `_7`, `_8plus` | Un evento por SKB encolado, según cuántos SKB tienen ese SN **incluido el nuevo**. La suma de las cubetas de 2 en adelante coincide con `phy_report_collisions`. |
| `phy_report_c2h_mult_1` … `_7`, `_8plus` | Un evento por C2H emparejado, según cuántos SKB tenían ese SN **antes** de retirar la primera coincidencia. Los C2H con cero coincidencias quedan en `phy_report_unmatched`, la clave existente. |
| `phy_report_c2h_overlap` | C2H emparejados excluidos de la latencia. Una vez que dos SKB con el mismo SN están pendientes simultáneamente, todos los emparejamientos de ese SN se consideran ambiguos hasta que se vacíe o se purgue, incluido el último aunque su multiplicidad sea 1. |
| `phy_report_c2h_latency_lt_*ms`, `phy_report_c2h_latency_ge_1024ms` | Tiempo monotónico desde la entrada al callback USB que encoló el SKB hasta que el handler C2H toma el lock de la cola, solo para emparejamientos sin solapamiento observado. Incluye C2H con estado de éxito o fallo. |
| `phy_report_purge_age_lt_*ms`, `phy_report_purge_age_ge_1024ms` | Edad desde la entrada al callback USB hasta la purga del temporizador. Cuenta cada SKB purgado, con o sin solapamiento, no eventos de purga. |

Los histogramas de tiempo tienen cubetas **disjuntas**: `[0,1)`, `[1,2)`, `[2,4)` y así hasta `[512,1024)` y `[1024,∞)` ms. Por ejemplo, `lt_4ms` cuenta solo `[2,4)`. Comparar deltas de instantáneas del mismo PHY; tras drenar, `sum(c2h_mult) = sum(c2h_latency) + c2h_overlap` para la ventana. La suma de `purge_age` cuenta SKB del PHY retirados por el temporizador, no descartes del desmontaje. La purga es compartida y se rearma con cada encolado, así que las edades no tienen por qué concentrarse en 500 ms.

«Sin solapamiento observado» no garantiza la identidad del SKB: quedan fuera los SN todavía en vuelo por USB, y un C2H tardío o duplicado puede coincidir con un SN ya reutilizado, incluso tras una purga. Un C2H sin coincidencia no distingue entre informe temprano, tardío o duplicado. La latencia incluye espera hasta procesar el C2H en el host y no mide tiempo por aire ni RTT de BA. El diagnóstico añade reloj y contadores cuando está habilitado; conserva el matching por primer SN, las solicitudes de informe, el temporizador y la selección de tasa.

**Validación offline:** ambos parches rtw88 aplicados sobre el SRPM local y compilados con MODPOST para Fedora `7.3.4-100.fc43.x86_64` (sin BTF al faltar `vmlinux`). La pila nueva usa `rtw_core_init_awdl_ba_ht40_sn` para impedir mezclas con módulos de la sonda HT40 anterior. Para repetir la prueba de los hooks con cola y reloj simulados, ejecutar `python3 -IB tools/test_rtw88_report_diag.py "$tree/$rel"` sobre el árbol parcheado. No se han obtenido mediciones del diagnóstico en hardware.

### A/B de HT40 MCS7 (GI largo)

Para una prueba física autorizada, seguir el comando de la sección siguiente con `opciones=(--rtw88-probe --ht40-mcs7)`. Para el control usar `opciones=(--rtw88-probe)`: mismos módulos, binario, archivo de 32 MiB, iPhone 14 estándar, canal y posición. El script rechaza combinar `--ht40-mcs7` y `--pollout-qos`. Verificar `awdl_ba_ht40_mcs7=Y` en variante y `N` en control. El intercambio de módulos compartidos puede interrumpir brevemente `wlo1`, igual que el control; su política TX no cambia y el script comprueba la recuperación de su perfil y ruta.

El alta de la variante exige 149/HT40+ (5745 MHz primario, 5755 MHz central) y un MIF reciente del par seleccionado que anuncie HT40 y RX MCS7. En el kernel, la selección exige una trama de datos AWDL QoS unicast inyectada, sin DS, en TXQ TID 3 de la estación AWDL registrada y autorizada, con el BA experimental vinculado y operativo. rtw88 vuelve a comprobar ancho/canal, capacidades HT del par y agregación ya habilitada por la ruta normal; se abstiene ante una tasa ya fijada o solicitada explícitamente. Solo pide MCS7 con `USE_RATE=1` y GI largo: conserva ancho, `RATE_ID`, fallback, reintentos y `AGG_EN` derivados por el controlador. El tráfico anterior a BA operativo sigue la selección normal.

| Delta de la sonda | Criterio tras drenar |
|---|---|
| `ht40_considered` | Cero en control; en variante cuenta candidatos que alcanzaron TXQ. Debe ser igual a `ht40_selected` más `ht40_skip_ba`, `ht40_skip_channel`, `ht40_skip_caps` y `ht40_skip_rate`. |
| `ht40_skip_*` | Primer límite que falló: BA/estación, radio/canal/ancho, HT/RX MCS7/ancho de estación, o selección previa/cola distinta. Esperar `skip_ba` al inicio antes de ADDBA; investigar exclusiones sostenidas durante TX BA operativo. |
| `ht40_selected`, `ht40_desc_ok`, `ht40_desc_mismatch` | Cero en control. En variante exigir `selected > 0`, `desc_ok = selected` y `desc_mismatch = 0`. `desc_ok` confirma conjuntamente QSEL 3, `AGG_EN=1`, `USE_RATE=1`, `DISDATAFB=0`, MCS7, 40 MHz y GI largo en el descriptor. Una selección sin descriptor puede indicar fallo antes de construirlo. |
| `use_rate`, `no_fallback`, `desc_rate_0x13`, `desc_bw_1`, `desc_short_gi` | En variante, bajo las condiciones del control (`use_rate=0`, `no_fallback=0`), `use_rate` debe acompañar a `ht40_desc_ok` y `no_fallback` mantenerse en cero. Los histogramas globales por sí solos no distinguen selección del valor nominal stock. |

Exigir la traza `operational` de TID 3 con `ampdu_flag` y `agg_en` coherentes, `/Upload` HTTP 200 con archivo íntegro y restauración completa. Comparar caudal del archivo, `would_block`, espera AWDL, errores USB y, si hay captura independiente, tasa/GI, reintentos y BA por aire. Los contadores confirman la petición al firmware, no la tasa efectiva ni el comportamiento del fallback por aire. Repetir control y variante antes de atribuir una diferencia de caudal.

### Comando de ejecución y A/B de POLLOUT QoS

Desde la raíz, anclar el mismo iPhone y obtener `pin` según la [guía de BA](ba-tx-resultado.md#siguiente-ensayo). Para la variante usar ambos flags; para repetir el control de 32 MiB, retirar **solo** `--pollout-qos` de `opciones`. Se usan la misma sonda, el mismo binario, archivo, canal y parámetros del controlador.

```bash
opciones=(--rtw88-probe --pollout-qos)
unit=hytsidrop-ensayo-ba.service
state=/run/hytsidrop-ensayo-ba
test -n "$pin" && test ! -e "$state" &&
  python3 -IB tools/esperar_awdl.py --plazo 30 &&
  bash tools/ensayo_ba.sh check "${opciones[@]}" &&
  sudo systemd-run --unit="$unit" --collect --service-type=exec --expand-environment=no \
    -p RuntimeMaxSec=9min -p TimeoutStopSec=infinity \
    -p "ExecStopPost=/usr/bin/bash -c 'if test -f $state/rollback.sh; then exec /usr/bin/bash $state/rollback.sh restore-auto; fi'" \
    /usr/bin/bash "$PWD/tools/ensayo_ba.sh" run "$(id -u)" "$pin" "${opciones[@]}"
```

La espera se ejecuta sin privilegios antes de pedir `sudo`: solo espera por sockets en cierre; si detecta una sesión activa, falla `ss` o vence el plazo, no se lanza el ensayo. `run` vuelve a comprobar el reposo antes del corte. El preflight de la variante exige un binario con soporte POLLOUT QoS. Antes del alta, el script comprueba el entorno del proceso `filin` que escucha en el puerto 9930: la variable debe estar ausente en el control y aparecer exactamente como `HYTSIDROP_TX_POLLOUT_QOS_EXPERIMENT=1` en la variante. El journal confirma el valor efectivo si la variante arranca correctamente. El rollback retira el drop-in temporal y comprueba que la variable esté ausente en el `filin` restaurado.

El journal de `hytsidrop-ensayo-ba.service` contiene la instantánea previa al alta y la última anterior a restauración. Durante la prueba, leer `rtw88_awdl_ba_tx` del PHY de `mon0` y muestrear `iw dev awdlibss0 station get "$peer"` mientras hay tráfico. La opción carga juntos los seis módulos reconstruidos, además del `mac80211` de BA. Cambia el offset de datos privados del bus; se renombra el símbolo de inicialización del core para rechazar en el cargador una mezcla de core y bus de distintas versiones. El rollback descarga la pila temporal, usa los módulos instalados y verifica la desaparición del parámetro. Si falla, conserva el estado de `/run` para el [reintento local](ibss-compact-kernel.md#ensayo-físico-temporal-pc--iphone-14-estándar).

**Validado offline para HT40 MCS7:** aplicación de parches y compilación/MODPOST con kernel-devel Fedora `7.3.4-100.fc43.x86_64` (sin BTF por falta de `vmlinux`). Nombres, vermagic y conjunto de dependencias iguales a los instalados; MODPOST puede listar `mac80211` dos veces al sumar el símbolo privado a los símbolos Fedora. El preflight permite únicamente la exportación privada adicional de mac80211 y comprueba que rtw88 la importe, además de comprobar que core y buses coincidan en la revisión de la sonda HT40. Pasaron `bash -n`, las pruebas de flags y entorno, el rollback de módulos simulado en control y variante (carga completa, fallo en cualquiera de los seis `insmod`, reintento tras fallo de descarga), y las pruebas de alta compacta. La validación física posterior de la variante se documenta arriba.
