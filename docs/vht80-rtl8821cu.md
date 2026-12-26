# Recepción AWDL VHT80 en RTL8821CU con rtw88

**Decisión: mantener 149 HT40+ como perfil de recepción.** En el Fedora observado no hay una ruta **demostrada** que conserve monitor, ACK de enlace y RX AWDL de 80 MHz en la RTL8821CU sin VHT-IBSS. Sí hay dos configuraciones soportadas por separado por Linux que merecen distinguirse de esa afirmación: una estación USB asociada que comparte el canal con un monitor, y un AP auxiliar VHT80 que sustituya la celda en la USB. Falta comprobar en ambas que el firmware reciba y confirme **tráfico AWDL**, no solo tráfico de infraestructura. `wlo1` no es necesaria para ninguna de las dos como radio AWDL.

## Qué se observó, sin cambiar la configuración

Consultas de lectura el 15 de diciembre de 2026: Fedora, kernel `7.3.4-100.fc43.x86_64`, `iw 6.17`; `ethtool -i` identifica `rtw88_8821cu`, firmware `24.11.0` en `wlp3s0f4u2`.

| Radio | Estado/capacidad observados |
| --- | --- |
| `phy1`, USB RTL8821CU | `awdlibss0` en 149, primario 5745 MHz, HT40+ con centro 5755 MHz; `mon0` comparte su MAC. La VIF managed del USB no estaba asociada. |
| `phy1`, capacidades | Estación, AP, IBSS y monitor; monitor listado como interfaz de software. VHT en 5 GHz, 1 flujo, MCS 0–9, SGI80; «neither 160 nor 80+80» no excluye 80 contiguos. `HT-IBSS` sí; `VHT-IBSS` y `ACTIVE_MONITOR` no anunciados. No declara combinaciones de interfaces de hardware. |
| `phy0`, `wlo1` | Estación asociada en 149 a 80 MHz, centro 5775 MHz; conserva la ruta por defecto. Es otro PHY: no sintoniza el USB ni confirma tramas dirigidas a su MAC AWDL. |

El bloque de 80 MHz para el primario 149 es **149/153/157/161, centro 155 (5775 MHz)**. Los cuatro canales estaban habilitados y `iw reg get` mostraba `CO` con 80 MHz en ese bloque. Esto no prueba que cualquier modo pueda iniciar emisiones: cuentan también las restricciones de cada PHY y de la definición de canal efectiva.

## Qué permiten Linux y rtw88

Fuentes de referencia: Linux estable `v7.3.4`, contrastado con el `iw phy` de Fedora; no se ensayaron cambios ni se reconstruyó el kernel de la distribución.

| Ruta en `phy1` | Veredicto |
| --- | --- |
| **IBSS HT40+ + monitor** | Es la configuración observada. El IBSS mantiene el canal y aporta al hardware el puerto con la MAC de recepción; el monitor entrega las tramas crudas a filin. Para unir un IBSS de 80 MHz, [`nl80211_join_ibss`](https://github.com/gregkh/linux/blob/v7.3.4/net/wireless/nl80211.c#L13607-L13627) requiere `HT_IBSS` **y** `VHT_IBSS`; sin el segundo devuelve `EINVAL`. Cambiar `CELL_WIDTHS_5GHZ` no resuelve esa barrera. |
| **Monitor pasivo solo a 80** | Linux permite pedir un `chandef` de 80 MHz en un PHY que solo tiene monitores levantados. [rtw88 traduce ese ancho](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/main.c#L823-L860) y el [8821C programa MAC, RF y baseband](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/rtw8821c.c#L578-L586). Es candidato a **captura**, no a un receptor AWDL fiable por sí solo: no hay un puerto activo soportado que aporte el auto-ACK para esa MAC. Poner la MAC en el netdev monitor o habilitar la captura de tramas de control/otras BSS no habilita auto-ACK. |
| **Monitor activo solo a 80** | No hay ruta soportada en esta instalación. [nl80211](https://github.com/gregkh/linux/blob/v7.3.4/net/wireless/nl80211.c#L4954-L4960) rechaza `MONITOR_FLAG_ACTIVE` con `EOPNOTSUPP` si falta `NL80211_FEATURE_ACTIVE_MONITOR`. Además, [`rtw_ops_add_interface`](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/mac80211.c#L185-L219) programa puertos AP/IBSS/estación y no acepta tipo monitor. El monitor de software que agrega [mac80211](https://github.com/gregkh/linux/blob/v7.3.4/net/mac80211/main.c#L1370-L1377) no es ese modo activo. |
| **Estación USB asociada a un AP en 149/80 + monitor pasivo** | Es la candidata si «conectada» significa **asociada**. El contexto lo da la asociación del USB, no `wlo1`; el monitor tendría que usar la MAC de estación **efectiva** (incluida cualquier aleatorización), igual que el TAP y la identidad AWDL local. Es una combinación plausible de una VIF de hardware con un monitor de software, no una segunda asociación ni un segundo canal. Falta demostrar RX e inyección AWDL mientras está asociada, auto-ACK a unicast AWDL fuera de su BSS y, por separado, Block Ack. Una asociación normal a 80 no prueba nada de ello. Un futuro ensayo debe evitar que la USB instale rutas por defecto o cambie DNS/prioridades del host, y verificar `wlo1` antes, durante y después. |
| **AP auxiliar VHT80 en la USB + monitor pasivo** | Si «conectada» solo significa que la USB sigue enchufada, un AP auxiliar en la USB es otra candidata: **sustituye** al IBSS, no se suma a la estación USB. Linux/mac80211 y [rtw88](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/mac80211.c#L447-L483) tienen modo AP, que no tiene el requisito de `VHT_IBSS`. El AP tendría que sostener 149/80 y aportar la MAC receptora, sin que el iPhone se asocie a él ni se cambie la red habitual. Falta verificar si el firmware confirma unicast AWDL de un par no asociado, si pasa sus frames al monitor y si mantiene Block Ack e inyección; beaconing añade uso de aire. Un AP oculto tampoco garantiza aislamiento RF. No es una alternativa que conserve la USB asociada como cliente: esta PHY no anuncia concurrencia AP+STA. |

**No se puede ensanchar solo `mon0` mientras el IBSS o la estación mantienen su propio contexto.** [`cfg80211_set_monitor_channel`](https://github.com/gregkh/linux/blob/v7.3.4/net/wireless/chan.c#L1814-L1824) comprueba que solo haya interfaces monitor en ejecución **en ese PHY** ([`cfg80211_has_monitors_only`](https://github.com/gregkh/linux/blob/v7.3.4/net/wireless/core.h#L264-L270)); de otro modo devuelve `EBUSY`. Se puede añadir un monitor de software al mismo PHY, pero no darle un ancho independiente. Que `wlo1` esté activa en `phy0` no produce ese `EBUSY`. Sí puede haber contención o interferencia entre equipos que comparten 149, aunque las rutas y la asociación de `wlo1` no cambien.

## Qué tendría que cambiar en filin si se verifica una candidata

- El [arranque actual](../tools/airdropd.sh#L210-L274) une el IBSS, elige ancho y ejecuta `filin` con `-N -F`. [`open_links`](../crates/filin-rs/src/lib.rs#L6401-L6467) usa `-N` para preservar el tipo de interfaz; **`-F` todavía intenta sintonizar al arrancar**, tolera el error y luego evita el salto de canal. El [helper nl80211](../crates/filin-rs/src/lib.rs#L9634-L9677) solicita `20_NOHT`; no sabe pedir ancho 80 y `center1`. En un monitor solo, ese intento podría pisar el ancho preparado fuera de filin. Para un contexto externo de estación/AP haría falta preservar y verificar el `chandef` efectivo, no inferirlo de `-F` ni contar con que falle el intento.
- [`build_announce_tlvs`](../crates/filin-rs/src/lib.rs#L7939-L7985) incluye HT (TLV 7) solo en MIF; el [perfil `rtl8821`](../crates/filin-rs/src/lib.rs#L8102-L8109) anuncia **1SS**, y no se emite TLV 17. El canal/OPCLASS en la secuencia de disponibilidad no sustituye el anuncio de capacidades. Solo tras verificar RX de 80 convendría ensayar un **IEEE 802.11 Container (TLV 17)** con el IE de capacidades VHT real de la USB, de **un solo flujo**, y medir cuándo lo necesita cada emisor (MIF/PSF). Si la asociación renegocia a 40/20, cambia de primario o cae, no se debe mantener el anuncio VHT80 como si el contexto siguiera disponible. Anunciar más de lo que puede recibir la radio puede hacer perder los datos y dejar solo reintentos de ancho menor.
- **Tres confirmaciones distintas.** El ACK inmediato 802.11 debe salir de la radio a tiempo SIFS; inyectarlo desde Rust por AF_PACKET no lo sustituye. El [ADDBA experimental](../crates/filin-rs/src/lib.rs#L8177) solo acepta la negociación: hay que comprobar el Block Ack real para A-MPDU en ese modo y TID. Los ACK TCP salen del TAP y requieren una ruta de inyección de retorno utilizable dentro de la ventana AWDL. Que el socket acepte la inyección o que llegue un ADDBA Response no acredita ninguna confirmación en el aire. VHT80 RX tampoco implica TX VHT: véase la [limitación de TX por trama de rtw88](../crates/filin-rs/RX-METRICS.md).

## Qué demuestran Owly y Metroid AirDrop

- [Owly, `injection/setup.rs`](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/crates/owly-radio/src/injection/setup.rs#L101-L135): en `shared` deja la estación asociada, añade un monitor pasivo con la MAC de la estación y se apoya en esta para el ACK. También tiene [AP auxiliar oculto](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/crates/owly-radio/src/injection/setup.rs#L500-L549) para exclusividad sin IBSS; su [configuración hostapd](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/crates/owly-radio/src/injection/setup.rs#L647-L666) no configura VHT80. La [tabla de drivers](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/crates/owly-radio/drivers.toml) no valida `rtw88_8821cu`; la RTL8812BU con `rtw88_8822bu` pudo enviar en `shared` pero el iPhone no listó al ordenador como receptor, aun con Wi-Fi y ping AWDL. Es una señal de que asociarse, sincronizar e inyectar no bastan para recibir el archivo.
- [Owly #62](https://github.com/t4t5/owly/pull/62) informa de 9–10 MB/s iPad → PC en vídeo y 11–14 MB/s en PDF, con **MT7921 PCIe parcheada**, canal **44**, monitor activo, anuncio VHT de **dos flujos** y cambios de agregación/retorno. No se aisló el efecto del ancho, no se probó 149 en ese ensayo y el PR se cerró sin incorporar. Es evidencia de viabilidad en otra pila, no de soporte en rtw88 ni una predicción para esta USB.
- [Metroid AirDrop, `SPEED.md`](https://github.com/namvunhatle/metroid-airdrop/blob/91b0ec63a1cc3052735083c384572b3c7b1a84cf/docs/SPEED.md) usa **Qualcomm/Android**, vdev monitor de 80 MHz en 149 con posible fallback a 20 y un NDI que todavía no transporta datos. Con el [parche de TLV 17](https://github.com/namvunhatle/metroid-airdrop/blob/91b0ec63a1cc3052735083c384572b3c7b1a84cf/userspace/patches/upstream/0009-owly-advertise-vht80-container.patch) en MIF y PSF, el **Mac** pasó de HT40 MCS15 a VHT80 2SS MCS8/9. Prueba que el anuncio puede cambiar lo que el par transmite, no que ambos iPhone elijan VHT80 1SS con esta USB. Sus resultados UDP y AirDrop no son equivalentes; sus límites de agregación, ventanas y TX muestran por qué el ancho solo no determina el caudal. No copiar su IE de dos flujos ni extrapolar su ruta NDI al RTL8821CU.

## Cuándo merece la pena y qué evidencia falta

VHT80 1SS MCS9 da **390 Mb/s PHY** con GI largo (≈433 Mb/s con SGI), frente a **135/150 Mb/s PHY** para HT40 1SS MCS7. Es margen para acortar las ráfagas si el emisor elige ese modo, no una previsión de MB/s de archivo. AWDL depende de ventanas de disponibilidad compartidas y el receptor no puede obligar al teléfono a quedarse en 149. El ancho de asociación del teléfono a su AP tampoco determina el ancho de sus MPDU AWDL. Si predominan los [silencios periódicos y las esperas de retorno](pausas-awdl.md), o hay bajadas de MCS por señal/contención, ensanchar el canal puede aportar poco o incluso empeorar el resultado. Priorizar VHT80 si las ráfagas efectivamente agotan su tiempo de aire en HT40 con buena señal y retorno sano, o si una captura muestra pérdidas porque el par realmente ya emite más ancho que el receptor.

1. **Primero medir la referencia HT40+ sin tocar `wlo1`.** Con una segunda radio pasiva de controlador distinto en 149/80, comparar las mismas MPDU AWDL entrantes y su radiotap RX (ancho, MCS, NSS, Retry, señal), así como ACK/Block Ack, tráfico de retorno y silencios por ventana. No confundir ancho configurado o eco TX con ancho observado por trama. En rtw88 el grupo sin señal puede sesgar las etiquetas de ancho; seguir la [interpretación de RX-METRICS](../crates/filin-rs/RX-METRICS.md#cómo-interpretar-el-ancho-en-rtl8821cu).
2. **En un ensayo futuro autorizado y limitado a la USB**, probar primero la estación compartida si se puede asociar a un AP 149/80 sin mudar el tráfico normal; considerar AP auxiliar solo si se admite sustituir la celda y prescindir de la asociación USB. Confirmar contexto estable, descubrimiento nativo y datos AWDL a la MAC correcta. Exigir RX VHT80 1SS real en filin y ACK inmediato correlacionado en la segunda captura; si se acepta ADDBA, exigir además A-MPDU/Block Ack reales, y verificar que el retorno TCP sale a tiempo. Ninguno de estos resultados se obtuvo en esta revisión.
3. **Comparar en condiciones repetibles.** Con iPhone 14 estándar e iPhone 8 por separado, y con el 14 Pro Max cuando esté disponible, mismo archivo local, posición y estado de asociación; repetir HT40+/candidato/HT40+. Registrar éxito de descubrimiento, inicio y cierre, SHA-256, MB/s sostenidos, duración de pausas, Retry, retransmisiones TCP y colas AF_PACKET/TAP. Verificar asociación, ruta y conectividad habitual de `wlo1` durante todo el ensayo. Si el ancho solo aparece en `iw`, si no hay ACK o si no mejora sostenidamente sin regresiones de recepción, conservar HT40+; no comprar otra USB basándose en el resultado PCIe ni cambiar el kernel para habilitar una capacidad no anunciada.

## Escucha simultánea con la radio interna

El 16 de diciembre se pudo crear un monitor pasivo adicional en el PHY de
`wlo1`, con el primario 149 compartido y la conexión de infraestructura
activa. El filtro de captura por la MAC de la USB seleccionó 361 tramas
observadas en ocho segundos de espera, todas con tasa reportada de 6 Mb/s.
El socket de captura informó cero descartes. Son tramas observadas sin
transferencia, por lo que no sirven para estimar la tasa de los ACK TCP.

`tools/medir_aire.sh` resume las tramas observadas por dirección, clase,
tasa y marcador de agregación según los campos que imprime tcpdump.
La salida contiene solo recuentos. Correlacionar el intervalo de captura
con las ventanas de radio y TCP del receptor. La clase de datos incluye
tramas distintas de los ACK TCP. La ausencia de etiqueta de A-MPDU en
esta salida no acredita que el emisor no agregue tramas. La radio interna
usa rtw88_8821ce y comparte familia de controlador con la USB.

La carga de las 07:50 del 16 de diciembre guardó 546 691 545 bytes en
85,918 s (6,36 MB/s) con SHA-256 idéntico al control. La escucha de diez
minutos coincidió con toda la carga y contó 707 437 tramas, sin descartes
del kernel en ese socket. De las 151 455 clasificadas como emitidas por
la USB, 123 236 figuran a 6 Mb/s, 28 217 a 24 Mb/s y dos a 12 Mb/s.
El contador mezcla descubrimiento y transferencia. La clasificación
textual dejó esas tramas en «other», sin poder asociarlas a los 97 433
ACK TCP sin datos que registró filin durante la carga. Se observaron dos
Block ACK dirigidos a la USB. No se vio marcador A-MPDU. La captura
no permite determinar la tasa específica de los ACK TCP ni verificar
agrupación sostenida. La próxima medición debe clasificar las cabeceras
802.11, AWDL e IPv6/TCP directamente y acotar la captura a /Upload.
La interfaz temporal se retiró automáticamente.

### Captura por cabeceras

La versión nueva de `tools/medir_aire.sh` pasa pcap por una tubería a
`tools/medir_aire.py`. Emite JSON por segundo Unix. Cada fila de
`counts` contiene dirección, clase, tasa reportada, presencia de
marcador A-MPDU y cantidad. Comparar únicamente los segundos completos
comprendidos entre el comienzo de /Upload y el guardado que registra
luftlift. Los segundos de los extremos quedan fuera para evitar mezclar
controles ajenos a la carga.

`ack_ofdm_airtime_us` estima la duración PHY de los ACK TCP emitidos
por la USB que se observaron como OFDM legado sin marcador de agregado.
Incluye preámbulo y símbolos OFDM. Excluye contienda, esperas, respuestas
de enlace y tramas que la segunda radio no recibió. Un cero para otra
modulación indica que no se estimó su duración. La clasificación TCP
cubre IPv6 directo e IPv4 sin fragmentar. Los A-MSDU se registran como
grupo separado. Los ACK de enlace sin emisor se cuentan solo cuando
van dirigidos a la USB. La falta de un marcador A-MPDU sigue sin
demostrar la ausencia de agregación.

El analizador se verificó con pcap sintético, ACK TCP sobre AWDL y
Block ACK. No guarda las tramas, direcciones ni contenido del enlace.

La captura por cabeceras del 16 de diciembre a las 09:10–09:11 coincidió
con una carga de 546 691 545 bytes en 83,131 s (6,58 MB/s), con el
SHA-256 de referencia. En 82 segundos completos se observaron 95 542
ACK TCP de la USB, todos a 6 Mb/s. Su tiempo PHY estimado fue de
17,21 s (21,0 % del intervalo), sin sumar contienda ni respuestas.
Se observaron además 93 542 ACK de enlace dirigidos a la USB y 26 008
Block ACK emitidos por ella a 24 Mb/s. Esto confirma uso sostenido de
Block ACK. La radio de escucha no mostró marcadores A-MPDU, por lo
que no se conoce el tamaño de los agregados. El 98,9 % de las 418 987
tramas entrantes clasificadas como datos TCP reportó HT MCS 7.

### Ensayo temporal de tasa de retorno

`tools/probar_tasa_usb.sh` verifica dos radios distintas, la USB
RTL8821CU, ambas en el primario 149, la ruta por wlo1 y el receptor sin
carga. A través de `fix_rate` solicita DESC_RATE24M (8) en el PHY de la
USB durante siete minutos y restaura el valor original al salir. Es un
control de diagnóstico de rtw88 para todas las tramas de datos de ese
PHY y desactiva su adaptación de tasa. No es un ajuste por ACK. La
captura independiente comprueba la tasa emitida durante la carga.
Comparar el mismo video en 5 GHz con el control de 83,131 s, contando
tiempo PHY de los ACK, ACK de enlace, Block ACK y pausas. Verificar
también descubrimiento y cierre antes de considerar cualquier cambio
duradero.

En Fedora 7.3.4-100.fc43, el ensayo se detuvo antes de crear el monitor
o escribir la tasa. La configuración del kernel tiene
`CONFIG_RTW88_DEBUGFS` desactivado y no expone `fix_rate`.

Como alternativa se preparó `patches/rtw8821cu-injected-ofdm24.patch`
sobre Linux v7.3.4. La rama nueva se limita al 8821C USB, datos unicast
inyectados sin estación asociada en 5 GHz y una solicitud explícita
de OFDM 24. El experimento `HYTSIDROP_ACK_OFDM24=1` de filin emite
esa solicitud solo para ACK TCP puros de retorno. El parche aplica
limpiamente al código estable. Falta compilar con las fuentes y el
paquete de desarrollo correspondientes a Fedora y validar en el aire.
El módulo rtw88_core se comparte con la radio interna. La eventual
prueba de carga del módulo requiere una ventana de mantenimiento o
un entorno separado para preservar la conexión habitual.

### Compilación para Fedora y ejecución pendiente

El módulo se compiló localmente con el SRPM y kernel-devel
7.3.4-100.fc43 de Koji. La revisión del parche de Fedora no encontró
cambios en rtw88 ni mac80211. Coinciden el vermagic, las dependencias
mac80211/cfg80211 y los 79 símbolos exportados del rtw88_core original.
La compilación externa omitió BTF porque no tenía el vmlinux. Se
generó también el binario release de filin.

`tools/ensayo_modulo_ofdm24.sh` prepara una prueba en memoria para
una ventana de mantenimiento local. Al recargar rtw88_core ambas
radios pierden conexión brevemente. El script monta filin solo dentro
del servicio USB, espera a recuperar la ruta por wlo1, captura durante
siete minutos y restaura el módulo original y el perfil al salir.
El procedimiento pasó comprobación de sintaxis. Falta validarlo en
el equipo con la recarga autorizada. Los módulos instalados en disco
siguen intactos.

`tools/resumir_aire.py` procesa el journal de la escucha entre los
segundos completos de una carga, usando el instante ISO del guardado
y elapsed_ms. Reprodujo los 95 542 ACK del control a 6 Mb/s y el 20,99 %
de tiempo de radio estimado. Aplicar el mismo cálculo al ensayo de
24 Mb/s y verificar que el archivo conserva su SHA-256.

El ensayo a 24 Mb/s guardó el archivo de referencia en 66,117 s
(8,27 MB/s, +25,7 %) con SHA-256 idéntico. En 65 segundos completos,
78 981 de 79 828 ACK TCP observados salieron a 24 Mb/s, 197 a 18 y
650 a 6. La estimación de tiempo PHY pasó de 20,99 % a 7,50 %.
Se contaron 20 009 Block ACK de salida y 78 285 ACK de enlace de
entrada. Es una sola comparación. Falta replicarla y probar archivos
largos antes de persistir el módulo. SELinux exigió la etiqueta
modules_object_t para el módulo temporal.

La segunda carga a las 09:39 guardó el mismo video en 64,072 s
(8,53 MB/s, +29,7 % frente a la referencia) con SHA-256 idéntico.
En 63 segundos completos, 79 379 de 80 202 ACK TCP salieron a
24 Mb/s (98,97 %), 186 a 18 y 637 a 6. El tiempo PHY estimado
fue 4,895 s (7,77 % del intervalo). Ambas cargas cortas muestran
una mejora. La duración de siete minutos sirve para el clip corto.
Para validar 6,34 GB, preparar una ventana que cubra la carga
completa y su cierre antes de activar la restauración.

### Ensayo largo del 16 de diciembre

El control original inmediato guardó 6 336 258 947 bytes en 1152,137 s
(5,50 MB/s). Al activar el parche, el mismo archivo llegó en 1385,897 s
(4,57 MB/s), con SHA-256 coincidente. Es una sola pasada larga por
condición y la diferencia no establece causalidad. La estimación de
escritura bajó de 5,91 a 4,26 MB/s entre el primer y último bloque de
aproximadamente 230 muestras. Las 1367 muestras parciales incluyen
una secuencia de 15/16 ranuras en 149. No aumentaron los descartes TX
del TAP. Se observaron 956 346 de 962 997 ACK a 24 Mb/s (99,31 %) y
58,542 s PHY estimados para los ACK OFDM (4,23 % del intervalo).
Por ello la pérdida sostenida de caudal ocurre también con el retorno
acelerado. Conservar como referencia el módulo original y usar el
experimento solo para pruebas hasta identificar la deriva larga.

### Ensayo de salida PC → iPhone del 24 de diciembre

El envío de 61 222 731 bytes de carga HTTP con SO_SNDBUF solicitado de
128 KiB llegó a 45 673 059 bytes tras unos 165 s. En una muestra de TCP
había 46 760 530 bytes confirmados, 173 654 pendientes y RTT de 563 ms.
La tasa física de salida sigue pendiente de medir en esta sesión.

El cuarto argumento `upload` de `tools/ensayo_modulo_ofdm24.sh` selecciona
`HYTSIDROP_UPLOAD_OFDM24=1`. El modo anterior sigue siendo `ack`.
Solo se solicita OFDM 24 en la RTL8821 fija de 5 GHz para TCP unicast
con al menos 512 bytes de datos, sin SYN, FIN ni RST y con puerto local
distinto del receptor 8771. El puerto remoto puede variar por DNS-SD.
La prueba requiere el módulo experimental para el kernel exacto. Su
carga y retirada afectan también a la Wi-Fi interna. Ejecutar solo en
una ventana de mantenimiento local. No reemplazar módulos en disco.

Repetir el mismo archivo, medir desde HTTP 200 de Ask hasta HTTP 200 de
Upload, comprobar el archivo en destino y contrastar los contadores
usb_tx/sender_data por tasa con bytes_acked y retransmisiones TCP.
El monitor clasifica por puerto local y puede contar otros flujos AWDL.
El modo de 24 Mb/s tiene un techo bruto de 3 MB/s. Para 20 MB/s se
requiere superar 160 Mb/s físicos, lo que excede HT40 de un flujo
(150 Mb/s con guarda corta). Harían falta más ancho o más flujos,
y verificar agregación y confirmaciones de enlace en transmisión.

Resultado del ensayo de salida. Entre los HTTP 200 de Ask y Upload,
el control tardó 235,666 s para 61 222 731 bytes y la prueba 68,743 s
para 61 222 732 bytes (0,260 y 0,891 MB/s). La radio auxiliar observó
44 747 tramas sender_data a 24 Mb/s, 1515 a 6 y 93 a 18. En una muestra
TCP a los 55,7 s se habían retransmitido 36 452 de 50 056 186 bytes.
Son dos envíos, sin réplica todavía. No se verificó el contenido en iOS.

### Selector temporal de salida del 25 de diciembre

El ensayo de tasas requiere el módulo experimental de varios perfiles y
el binario de filin de la misma revisión. El módulo original permanece
en disco. En una ventana de mantenimiento local, pasar al script
`tools/ensayo_modulo_ofdm24.sh` la ruta del módulo, la de filin, la
duración en segundos, `rates` y el UID de la persona que hará las pruebas.
Al cargar y restaurar el módulo se desconectan las dos tarjetas.
La interfaz interna debe volver al canal 149 y conservar la ruta por
defecto. La celda auxiliar de la USB debe quedar en 149 con HT40+.

El perfil inicial es 54 Mb/s. Entre envíos, usar `tools/tasa_envio.sh`
sin argumento para consultar el valor solicitado, o pasar uno de estos
argumentos. El proceso de radio lee el cambio una vez por segundo.

- `default` deja al controlador elegir.
- `24` solicita OFDM a 24 Mb/s como control.
- `54` solicita OFDM a 54 Mb/s.
- `ht40` solicita MCS7 con 40 MHz y guarda larga (135 Mb/s brutos).

El selector afecta a TCP saliente con al menos 512 bytes de carga, solo
en el canal 149 de la Realtek fija y con puerto local distinto de 8771.
Se excluyen SYN, FIN y RST. Las confirmaciones de entrada mantienen el
perfil habitual. El acceso al selector caduca al restaurar el módulo.

Repetir el mismo envío corto con el teléfono en la misma posición y red.
Registrar aceptación, respuesta final HTTP, tamaño y duración. Comprobar
con `tools/resumir_aire.py` el campo `usb_upload_by_rate` en segundos
completos. Un valor solicitado no garantiza la tasa emitida. Las marcas
de ancho y guarda dependen del controlador de la radio observadora.
Comparar las retransmisiones TCP por byte y la velocidad útil. Si se
pierde la conexión, volver a 24 entre intentos. No persistir cambios
hasta validar la recepción de ambos teléfonos y los envíos largos.

Prueba OFDM54 del 25 de diciembre. El iPhone respondió HTTP 200 al
terminar la carga de 61 222 732 bytes en 26,795 s (2,285 MB/s).
Durante los 26 segundos completos la radio observó 44 412 de 45 511
tramas de salida a 54 Mb/s (97,59 %). No se comprobó el archivo en iOS.
A las 11:35:28 filin registró el cambio al perfil HT40 MCS7.

HT40 MCS7 del 25 de diciembre. HTTP 200 de Ask a Upload en 20,835 s
para 61 222 732 bytes (2,938 MB/s). De 44 819 tramas de salida observadas
en 20 segundos completos, 43 748 usaron MCS7, 40 MHz y guarda larga.
La radio registró 44 212 ACK individuales de entrada y ninguna marca
A-MPDU. Esto sugiere comprobar la agregación en transmisión. La ausencia
de marcas por sí sola no demuestra que no haya agregación.

### Ensayo A-MSDU de dos segmentos

El perfil temporal `amsdu` requiere HT40+ en 149 y MTU de mon0 de al
menos 3000. AWDL y la interfaz interna conservan sus MTU. La ruta de
salida intenta agrupar dos segmentos TCP IPv6 consecutivos del mismo
flujo ya disponibles en el TAP. Cada subtrama tiene su secuencia AWDL.
Si la segunda no encaja, queda primera en la cola para el ciclo siguiente.
Si la inyección del par falla, se conserva la ruta individual. Un retroceso
de secuencia desactiva el emparejado para el flujo observado hasta que
cambie la conexión. La aceptación por el socket no acredita entrega.

Contrastar el contador de pares inyectados con usb_tx/awdl_amsdu de la
radio observadora, duración hasta HTTP 200, bytes TCP retransmitidos y
archivo recibido. Volver a `ht40` entre envíos. Esta prueba no establece
una sesión A-MPDU. Véase [el análisis del controlador](ampdu-driver.md).

Primera prueba A-MSDU del 25 de diciembre. El iPhone respondió HTTP 200
tras 20,552 s para 61 222 732 bytes (2,979 MB/s). Las 1806 tramas A-MSDU
observadas se concentraron entre 11:42:03 y 11:42:06. Después continuaron
las tramas individuales. La causa exacta del retroceso TCP no se registró.
La revisión siguiente reintenta el agrupamiento tras avanzar 256 KiB desde
la marca anterior y lo suspende durante el resto del flujo al tercer episodio.

Segunda prueba A-MSDU. Entre 11:45:06,159 y 11:45:25,676 se completaron
61 222 732 bytes con HTTP 200 (19,517 s, 3,137 MB/s). Las 2685 tramas
agrupadas se observaron en los segundos 06 a 10. Desde el segundo 11
hasta el final solo se observaron datos individuales. Es compatible con
el límite de tres retrocesos, sin registro de los eventos para confirmarlo.
El siguiente ensayo sustituye el corte permanente por pausas de 256 KiB,
512 KiB, 1 MiB, 2 MiB y 4 MiB como máximo. Registra pausa y reanudación
de elegibilidad. Un solapamiento TCP no demuestra pérdida de radio.

Recuperación progresiva del 25 de diciembre. Entre 11:51:09,291 y
11:51:27,903 el iPhone confirmó 61 222 731 bytes con HTTP 200 en
18,612 s (3,289 MB/s). Se registraron ocho pausas y ocho reactivaciones.
La radio observó 9502 tramas A-MSDU en 18 de los 19 segundos de reloj
que tocó la carga, con 687 en el último segundo parcial. Un único envío
por variante no permite separar el efecto del cambio de la variación
de radio. Repetir el mismo archivo con este perfil antes de ajustarlo.

Repetición sin cambios a las 11:52:18,427. HTTP 200 a las 11:52:36,050
para 61 222 732 bytes en 17,623 s (3,474 MB/s). Se observaron 11 994
tramas agrupadas entre los segundos 18 y 36, ambos incluidos. Hubo seis
pausas y cinco reactivaciones. El último intervalo de recuperación no
terminó antes del cierre. Los dos envíos suman 122 445 463 bytes en
36,235 s (3,38 MB/s). Sigue pendiente medir un archivo más largo.

Carga larga PC → iPhone del 25 de diciembre. HTTP 200 a las 11:54:36,925
y 11:58:07,600. Se enviaron 678 267 837 bytes en 210,675 s (3,219 MB/s).
Los 14 intervalos completos de unos 15 s oscilaron entre 2,918 y 3,914 MB/s.
El último fue el más rápido. Se observaron 56 pausas y 56 reactivaciones
de elegibilidad. A los 155 s, TCP registraba 140 036 bytes retransmitidos
de 499 605 293 enviados (0,028 %). Un solapamiento no implica que la
agrupación causara pérdidas. Comparar con pausas limitadas a 1 MiB
manteniendo HT40, el archivo y la posición, sin agrupar retransmisiones.

Perfil amsdu3 del 25 de diciembre. Se limita TCP_MAXSEG a 1180 antes
de conectar solo el socket de envío. Se admite un cuerpo de hasta 3839 B
y MTU 3900 en mon0. Se vuelve a pares o individuales si no cabe el grupo.
Ambos perfiles experimentales limitan ahora la pausa a 1 MiB.

El iPhone confirmó 61 222 732 bytes en 27,418 s (2,233 MB/s). El monitor
observó 8413 tramas triples y 883 dobles, incluyendo posibles reintentos.
Hubo 19 pausas por solapamiento. La captura no demuestra entrega de cada
triple. Cambiaron a la vez el MSS, el tamaño de grupo y el máximo de pausa.
Probar pares con la pausa de 1 MiB y MSS habitual antes de atribuir causas.

Comparación de pares del 25 de diciembre. Con amsdu (1 MiB), HTTP 200
en 18,559 s para 61 222 732 bytes (3,30 MB/s), 12 081 pares en 18 segundos
completos. Con pair4 (4 MiB), HTTP 200 en 56,167 s para 61 222 731 bytes
(1,09 MB/s), 9455 pares en los segundos completos observados. Solo hubo
observaciones en 46 de 55 segundos completos. A los 35,277 s el emisor
registró 253 839 bytes. El resto se envió a 2,92 MB/s. La primera pausa
pidió 256 KiB, igual en ambos perfiles. No atribuir el retraso inicial al
límite de 4 MiB. Repetir pair4 registrando TCP desde la aceptación.

Segundo intento pair4, 12:13:43. El iPhone aceptó. A las 12:14:43 el
emisor agotó el tiempo de escritura con 188 300 bytes entregados al socket.
TCP confirmó solo 2777 bytes acumulados de la conexión, incluida la
negociación. Hubo un solapamiento a las 12:13:59 con pausa de 256 KiB.
El bloqueo precede al uso del tope de 4 MiB. El kernel informó de faltas
de informes TX del firmware, también presentes en envíos exitosos. No se
ha determinado la causa. La interfaz ahora avisa cuando pasan tres segundos
sin actualización y conserva el error del envío. Se seleccionó OFDM24
sin agrupación como control de arranque, sin cambiar el controlador.

Control OFDM24 sin agrupación del 25 de diciembre. Dos HTTP 200 para
61 222 732 bytes en 41,654 y 41,506 s. Tras pasar de 3-2 a 1-1.3 el
dispositivo anunció USB 2.00 a 480 Mb/s detrás de un hub. Ambos arranques
registraron Ofdm24. La segunda captura no produjo observaciones con el
filtro anterior. No atribuir la diferencia de 0,15 s al puerto. El nuevo
mon0 se creó con MTU 1500. Para repetir A-MSDU, restaurar la MTU y
reiniciar la captura con la dirección actual de mon0.

### Arranque adaptativo experimental

Con el módulo temporal, usar `tools/tasa_envio.sh auto` entre envíos.
El selector inicia en auto:00000 (OFDM24 para datos grandes). El emisor
mide TCP_INFO del socket TLS cada 100 ms tras las cabeceras de Upload.
Tras tres muestras con avance y al menos 256 KiB confirmados, si queda
tráfico pendiente y la ventana está abierta, pide HT40 con pares para
el puerto TCP local de ese envío. Los demás puertos siguen en OFDM24.
La sincronización del selector utiliza flock y escrituras de longitud fija.

Dos segundos sin progreso con datos pendientes y ventana abierta devuelven
la transmisión a OFDM24. Puede volver a acelerar una vez. Tras la segunda
caída permanece en OFDM24 hasta terminar. El cambio afecta a las tramas
nuevas y no fuerza un reintento de TCP. El HTTP 200 de Upload confirma
la carga. TCP_INFO contabiliza bytes TCP, incluido el coste TLS.

En TLS local se verificaron la promoción y el retorno al finalizar. Con
ventana de recepción cerrada se mantuvo el perfil conservador. Pendiente
contrastar la transición con la segunda radio y la transferencia física.

Primera prueba adaptativa. El 25 de diciembre a las 12:25:41,433 se
aceptó el envío. Filin aplicó el perfil rápido a los 340 ms. La captura
confirmó OFDM24 y después HT40 con pares. HTTP 200 a las 12:26:12,556
para 61 222 731 bytes en 31,123 s (1,97 MB/s). A los 15,068 s el emisor
había escrito 35 186 659 bytes. En los 15,019 s siguientes escribió
24 446 420 bytes. No hubo retorno a OFDM24 hasta el cierre. Se registraron
seis pausas de agregación, independientes del cambio de tasa adaptativo.

Repetición adaptativa del 25 de diciembre. HTTP 200 de Ask a Upload
entre 12:27:10,930 y 12:27:30,855 para 61 222 732 bytes (3,073 MB/s).
Filin aplicó HT40 a los 1,046 s. El emisor registró 45 017 660 bytes
en 15,076 s y los 16 205 072 restantes en 4,850 s. Se observaron
12 714 pares en 19 segundos completos. Solo hubo cuatro muestras TCP.
La última, con 54 374 162 bytes enviados, indicó 21 528 retransmitidos
(0,040 %). No se reprodujo la caída sostenida del envío anterior.

Carga larga adaptativa del 25 de diciembre. El iPhone confirmó 678 267 836
bytes en 265,389 s (2,556 MB/s). Filin cambió a HT40 tras 0,657 s y solo
regresó a OFDM24 al cierre. Se registraron 100 reactivaciones de pares.
A los 213 s TCP había retransmitido 226 980 de 535 914 266 bytes (0,042 %).
La carga larga previa duró 210,675 s con otro perfil y antes de mover la
USB. No se puede atribuir la diferencia al arranque. Comparar con pares
fijos de 1 MiB en el mismo puerto y con el mismo archivo.

### Recuperación selectiva y evidencia de Block Ack

En la carga de 678 MB las 100 pausas coincidieron con intervalos entre
muestras de TCP_INFO en los que aumentó bytes_retrans (86 muestras).
Esto no identifica la causa de cada solapamiento. El modo adaptativo
ahora envía un solapamiento aislado de forma individual y conserva la
agrupación para datos nuevos. Si vuelve a ocurrir dentro de 256 KiB de
avance, se aplica la pausa progresiva. Tras 4 MiB sin solapamientos se
reinicia la penalización. Los perfiles fijos conservan la regla anterior.

El observador registra tx_ampdu_multi al observar dos secuencias QoS
distintas con la misma referencia radiotap, par y TID. tx_ampdu_ba_match
exige además un Block Ack comprimido de ese par que cubra dos secuencias.
Conserva solo el último grupo durante el segundo actual y el siguiente.
No establece una sesión de transmisión. La falta de marcas de agregación
en la radio observadora es inconclusa.

### Comprobación del anuncio HT del iPhone

El 25 de diciembre, tras recuperar la USB, se detectó un único par en 149
y la búsqueda AirDrop confirmó el iPhone. El detector actualizado registró
dos anuncios de 9 bytes con large=false. Wireshark, en
[awdl_tag_ht_capabilities](https://github.com/wireshark/wireshark/blob/master/epan/dissectors/packet-awdl.c),
interpreta los bytes 2 y 3 en little endian y usa la máscara 0x0800.
La longitud de nueve bytes es válida. El detector también rechaza TLV
duplicados. No se acreditó capacidad de 7935 bytes y se mantiene el
límite conservador de 3839. Cinco segmentos completos no caben en él.
El descubrimiento no incluyó carga de archivos.

## Ensayo VHT-IBSS del 26 de diciembre de 2026

La [extensión del transporte USB](../patches/rtw88-usb-awdl-vht80.patch) es experimental y se aplica después del parche de tasas. Con `awdl_rates=1 awdl_vht80=1` habilita VHT-IBSS al registrar exclusivamente la 8821CU. Las comprobaciones de canal y regulación de Linux siguen activas. No cambia el controlador PCIe. En 149/80 con centro 155, para la solicitud explícita VHT MCS7 de un flujo y guarda larga, selecciona el descriptor de 80 MHz únicamente en el camino AWDL sin estación. El firmware puede bajar la tasa. El modo HT40 sigue pidiendo HT MCS7. Esta prueba no activa BA ni anuncia capacidades al iPhone.

En Fedora 43 con kernel 7.3.4-100.fc43.x86_64 se consiguió el contexto IBSS en 5745 MHz, ancho de 80 MHz y centro 5775 MHz. Un monitor temporal en la PCIe observó tramas físicas VHT de un flujo emitidas por la USB. Se enviaron pares sintéticos con EtherType experimental 0x88b5 dirigidos solo a la MAC local de wlo1. El receptor comprobó contenido y posición, contó una vez cada identificador y descartó capturas con FCS inválido. No hubo datos de archivos, IP ni interacción con teléfonos.

En la primera serie con recuento parcial, VHT80 completó dos ráfagas a 4,836 y 4,793 MB/s, con 350 posiciones únicas de 383 aceptadas. HT40 completó las 512 posiciones. La repetición con cinco segundos de presupuesto de envío por modo produjo los datos siguientes.

| Orden | Aceptadas por el socket de 512 previstas | Únicas en PCIe | Ráfagas completas de 128 | Finalizaciones USB por encima de 20 ms |
|---|---:|---:|---:|---:|
| HT40 A | 512 | 512 | 4 | 18 |
| VHT80 A | 147 | 144 | 1 | 129 |
| VHT80 B | 195 | 191 | 1 | 179 |
| HT40 B | 512 | 512 | 4 | 32 |

Los totales de finalizaciones son deltas entre cortes por modo. Hubo cero errores de finalización y cero descartes registrados por el capturador. De las 335 posiciones VHT80 de la repetición, 327 usaron MCS7 y ocho un MCS inferior. La ausencia de una posición en la observación independiente no permite localizar la pérdida. Los tiempos de las ráfagas usan 2 840 bytes de relleno útil por par entre primera y última posición. No miden el caudal de AirDrop. La degradación bajo carga impide recomendar VHT80 como perfil activo. Se restauraron HT40+, la MTU 3900, la retención por tiempo y la ruta de wlo1.

### Repetir en este host

El [ensayo local](../tools/ensayo_vht80.sh) necesita USB rápida con la ventana activa, el mismo hardware y ambas radios libres de otras pruebas. La operación detiene temporalmente el servicio USB y carga solo el transporte de laboratorio. Usar desde la raíz del proyecto, con los requisitos de compilación de [USB rápida](usb-rates.md). El modo check no transmite.

```bash
ko=$(bash tools/build_usb_rates.sh --vht80)
python3 -B tools/check_usb_rates.py "$ko"
sudo bash tools/ensayo_vht80.sh check "$ko"
```

Para el ensayo físico local, la restauración queda en ExecStopPost. Una serie incompleta marca la unidad como fallida aunque se haya restaurado el servicio. Confirmar la línea de restauración en el journal.

```bash
sudo systemd-run --unit=hytsidrop-vht80 --collect --wait --service-type=exec --expand-environment=no \
  -p RuntimeMaxSec=110s -p TimeoutStopSec=100s \
  -p "ExecStopPost=/usr/bin/bash -c 'if test -f /run/hytsidrop-vht80/ensayo_vht80.sh; then exec /usr/bin/bash /run/hytsidrop-vht80/ensayo_vht80.sh restore; fi'" \
  /usr/bin/bash "$PWD/tools/ensayo_vht80.sh" run "$ko"
journalctl -u hytsidrop-vht80.service -n 40
```
