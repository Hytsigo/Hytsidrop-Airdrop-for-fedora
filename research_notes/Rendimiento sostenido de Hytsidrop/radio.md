# Radio: límite realista de 149 HT40+ 1×1, presupuesto AWDL, agregación y VHT80

## ¿Cuál es el límite realista del canal 149 HT40+ 1×1 de Hytsidrop y cómo se compara con un WiFi convencional de 200 Mbps medido en otro PC?

### Takeaway
El techo físico del enlace es **135–150 Mb/s (16,9–18,75 MB/s)** por ser un solo flujo a MCS 7; aplicando la mejor disponibilidad AWDL observada (93,75 %), una eficiencia MAC con agregación (~85 %) y un retorno del orden del 10 % del aire, el techo práctico ronda **~12 MB/s**, y con el patrón de pausas lento baja a **~9 MB/s**, es decir, por debajo del objetivo de 10 MB/s. Lo hoy medido va de **3,74 a 6,82 MB/s** (29,9–54,6 Mb/s). Frente a una referencia convencional de 200 Mbps (= 25 MB/s), el objetivo de 10 MB/s es el **40 %** de esa referencia, el mejor resultado medido el **27 %** y un 149 HT40+ perfecto no pasaría del **~48 %**: la configuración actual no puede igualar por sí sola un enlace WiFi convencional de 200 Mbps; solo VHT80 (433 Mb/s PHY) tendría margen para superarlo.

### Cited Findings
- La radio USB ofrece un flujo espacial, HT20/40, MCS 0–7; a 40 MHz, HT40 MCS 7 da **135 Mb/s con GI largo y 150 Mb/s con GI corto**; a 20 MHz, **65 y 72,2 Mb/s**. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- VHT80 1SS MCS 9: **390 Mb/s PHY con GI largo (≈433 Mb/s con SGI)**, frente a 135/150 Mb/s de HT40 1SS MCS 7. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Resultados medidos con el mismo vídeo de 546 691 545 bytes (iPhone 8 → RTL8821CU en 149 HT40+): **3,74–4,16 MB/s** con asociación al AP (huecos 32–33 %), **5,46 MB/s** con el AP desconectado, **6,45 MB/s** con 5 GHz confirmado, y **6,63 MB/s** (82,401 s) en la prueba con NAPI/GRO; el mejor caudal absoluto registrado es **6,82 MB/s** (844 290 648 B en 123,827 s, iPhone 14 Pro Max, otro vídeo). — [docs/pausas-awdl.md](../../docs/pausas-awdl.md), [docs/bandas-iphone.md](../../docs/bandas-iphone.md), [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- Transferencia larga verificada: 6 336 258 947 bytes en 1610,872 s = **3,93 MB/s**; una repetición posterior dio 1404,940 s = **4,51 MB/s**, con caída de 6,18 a 3,54 MB/s dentro de la misma carga. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md), [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- El bus USB negoció **480 Mb/s**, muy por encima de la meta de 80 Mb/s útiles; no es el cuello de botella nominal. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- En las muestras, HT MCS 7 está presente en **>98 % de las MPDU** y el bit Retry oscila entre **1,61 % y 2,26 %** (cargas cortas) y 2,61→3,35 % (traza larga): el emisor ya transmite casi al máximo MCS de 1×1, el límite no es la modulación. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md), [docs/bandas-iphone.md](../../docs/bandas-iphone.md), [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- El iPhone 8 admite 802.11ac con MIMO y el 14 Pro Max 802.11ax 2×2 (capacidades de ficha, no el modo negociado en cada trama AWDL). — [docs/fuentes-bandas-awdl.md](../../docs/fuentes-bandas-awdl.md), [Apple iPhone 8](https://support.apple.com/en-us/111976), [Apple iPhone 14 Pro Max](https://support.apple.com/en-us/111846)
- Referencia externa de WiFi de infraestructura: en caja de Faraday, Stute et al. midieron **270 Mbit/s de infraestructura** (y 259 de AWDL, 529 en total) con Macs y AP APU; con un solo flujo la referencia del AP fue 546 Mbit/s. — [Stute et al., MobiCom 2018 §7.5](https://arxiv.org/html/1808.03156v1#S7.SS5), resumido en [docs/fuentes-bandas-awdl.md](../../docs/fuentes-bandas-awdl.md)

### Inferences
- **Cálculo del techo práctico (propio, supuestos explícitos):** 135 Mb/s × 0,9375 (15/16 EAW en 149) × 0,85 (eficiencia MAC con A-MPDU y contención) × 0,90 (10 % del aire para retorno) ≈ **97 Mb/s ≈ 12,1 MB/s**. Con el patrón lento (11/16): 135 × 0,6875 × 0,85 × 0,90 ≈ **71 Mb/s ≈ 8,9 MB/s**, insuficiente para 10 MB/s. Son estimaciones de ingeniería, no mediciones.
- **Eficiencia actual observada dentro de las ráfagas:** el mejor caudal sin descontar más que los huecos >65 ms fue 6,94 MB/s = 55,5 Mb/s ≈ **41 % de los 135 Mb/s PHY**; el techo con buen agregado (~85 %) tendría margen de ~2× solo dentro de ráfaga.
- **Conversión frente a 200 Mbps (propia):** 200 Mbps = 25 MB/s. 10 MB/s = 80 Mbps = **40 %**; 6,82 MB/s = 54,6 Mbps = **27,3 %**; 3,93 MB/s = 31,4 Mbps = **15,7 %**; techo HT40 ~12 MB/s = 96 Mbps = **48 %**; VHT80 techo ~39 MB/s = 311 Mbps = **156 %**. El reparto de causas del 200 Mbps del otro PC no es el mismo problema: asociación continua, probablemente 2×2 y sin ventanas AWDL.
- Que MCS 7 >98 % y Retry <3,4 % coexistan con solo 41 % de eficiencia en ráfaga apunta a **aire gastado en pausas cortas, contención, cabeceras/confirmaciones y posible falta de agregación**, no a mala señal.

### Gaps
- **La cifra de 200 Mbps medido en otro PC no tiene fuente primaria en este repositorio** (ni metodología: ¿iperf LAN, speedtest, qué canal/ancho/MCS, qué radio?). No se pudo verificar ni comparar en condiciones equivalentes; queda como premisa del encargo.
- No existe medición en el aire de la tasa PHY efectiva por trama (el descriptor rtw88 puede etiquetar ancho/MCS sin señal); falta una segunda radio pasiva para confirmar 40 MHz y MCS reales, como ya se pidió en [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md) y [crates/filin-rs/RX-METRICS.md](../../crates/filin-rs/RX-METRICS.md).
- No hay medición de cuánto del techo teórico consume la ruta USB/CPU/escritura en condiciones de pico (los descartes y `EAGAIN` se contaron, pero no un techo aislado).

## ¿Cuál es el presupuesto temporal del ciclo AWDL y qué tasa útil exige 10 MB/s?

### Takeaway
Un ciclo AWDL son **16 EAW de 65,536 ms = 1048,576 ms**: una ranura fuera de 149 cuesta **6,25 %** del tiempo y cinco fuera cuestan **31,25 %**; lo observado en las cargas encaja con **7,06 %** (patrón rápido) y **31,86 %** (patrón lento). Con solo un 7 % de pausas, 10 MB/s de media exigen **10,76 MB/s durante las ráfagas** (86 Mb/s = 64 % de los 135 Mb/s PHY); con el patrón lento serían **14,55 MB/s en ráfaga** (116 Mb/s), que sumado al retorno ya supera el techo PHY de 1×1: **10 MB/s es inalcanzable en 149 HT40+ mientras persista el patrón de 5/16 fuera del canal**.

### Cited Findings
- Una AW normal son 16 TU (16,384 ms); con presencia 4, una EAW ocupa 64 TU (**65,536 ms**); dieciséis EAW forman un ciclo de **1048,576 ms**. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md), [Stute et al., MobiCom 2018](https://arxiv.org/abs/1808.03156)
- Familias de hueco observadas: **70,53 ms** en la carga rápida y **135 / 204–205 ms** en las lentas, con periodo 1048,5–1048,6 ms; las duraciones teóricas de 2 y 3 EAW son **131,072 y 196,608 ms** y de 1 EAW, **65,536 ms**. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md), [docs/fuentes-bandas-awdl.md](../../docs/fuentes-bandas-awdl.md)
- Fracción de silencio medida: **7,5 %** en la rápida (6,152 s de 82,401 s) y **32,4 / 33,3 / 33,3 %** en las lentas; caudal descontando esos huecos: **7,17 MB/s** (rápida), **5,73 / 5,98 / 5,61 MB/s** (lentas). — [docs/pausas-awdl.md](../../docs/pausas-awdl.md)
- Los porcentajes **31,86 %** y **7,06 %** citados en el análisis de bandas corresponden a 41,91/131,567 s (reconexión A) y 5,98/84,786 s (5 GHz); recalculados por mí coinciden. — [docs/bandas-iphone.md](../../docs/bandas-iphone.md)
- A/B/A sobre el mismo vídeo: al desconectar el AP del iPhone los huecos cayeron de **46,37 a 6,87 s** y el caudal subió de **3,80 a 5,46 MB/s** (+43,5 %); la reducción de silencios (39,50 s) explica ~91 % del ahorro. — [docs/awdl-asociacion.md](../../docs/awdl-asociacion.md), [docs/pausas-awdl.md](../../docs/pausas-awdl.md)
- Para 10 MB/s hacen falta **80 Mb/s útiles**, un 51 % más que la sexta prueba (6,63 MB/s); con un 7 % de pausas se necesitan **~10,76 MB/s en el resto del tiempo**. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md), [docs/bandas-iphone.md](../../docs/bandas-iphone.md)
- A 6,94 MB/s descontando huecos (mejor observado), el ritmo dentro de ráfaga queda muy por debajo de los 10,76 MB/s exigidos; el propio documento concluye que eliminar solo las pausas restantes no acerca a 10 MB/s. — [docs/bandas-iphone.md](../../docs/bandas-iphone.md), [docs/fuentes-bandas-awdl.md](../../docs/fuentes-bandas-awdl.md)
- La secuencia lenta candidata (`149×6, 2,2, 6, 149×5, 2,2`) deja 5 de 16 ranuras fuera de 149; la rápida, 1 de 16. Son anuncios de pares sin atribución de emisor ni sintonía efectiva medida. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md), [docs/awdl-asociacion.md](../../docs/awdl-asociacion.md)

### Inferences
- **Presupuesto temporal (cálculo propio a partir de los valores citados):** tasa media 10 MB/s ⇒ 80 Mb/s. Con `d` = fracción de reloj disponible para datos (= 1 − pausas − retorno):

| Pausas AWDL | Retorno (aire) | `d` | Tasa exigida en ráfaga | Mb/s exigidos | % de 135 Mb/s |
|---|---:|---:|---:|---:|---:|
| 6,25 % (1/16) | 0 % | 93,75 % | 10,67 MB/s | 85,3 | 63 % |
| 6,25 % | 10 % | 83,75 % | 11,94 MB/s | 95,5 | 71 % |
| 6,25 % | 20 % | 73,75 % | 13,56 MB/s | 108,5 | 80 % |
| 31,25 % (5/16) | 0 % | 68,75 % | 14,55 MB/s | 116,4 | 86 % |
| 31,25 % | 10 % | 58,75 % | 17,02 MB/s | 136,2 | **101 %** |
| 31,25 % | 20 % | 48,75 % | 20,51 MB/s | 164,1 | **122 %** |

- Con el patrón lento, un retorno del 10 % ya exige 136,2 Mb/s, por encima de los 135 Mb/s PHY; incluso con retorno nulo hacen falta 116,4 Mb/s (86 % del PHY), sin margen para reintentos ni contención: **el objetivo 10 MB/s requiere el patrón rápido (1/16) como condición necesaria**, además de retorno barato y agregación (ver pregunta siguiente).
- La disponibilidad 15/16 da un multiplicador de 1,067 sobre la media (10/0,9375); el patrón 11/16 exige ×1,455. Es decir, **las pausas lentas cuestan ~36 % más ráfaga por byte** que las rápidas, antes de tocar ningún parámetro de radio.
- Los huecos medidos son entre lecturas de MPDU en espacio de usuario, no silencio RF; dentro del tramo «activo» quedan huecos de 1–20 ms no descontados (en la traza larga pasaron de 72 100 a 10 046 y de 3185 a 13 741 por tramo de 240 s), por lo que la tasa real «en el aire dentro de ráfaga» es mayor que la tasa ex-huecos>65 ms. — [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)

### Gaps
- No está medido qué fracción del tiempo disponible transmite realmente el iPhone dentro de cada EAW (pacing, exportación de Fotos, temperatura); los datos solo acotan huecos en el receptor.
- La atribución de la secuencia de canales al emisor sigue sin demostrarse (`active_sequences` mezcla pares sin MAC ni fase), así que el 31,86 % es una coincidencia fuerte con el patrón publicado, no una medición de sintonía. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md)
- No hay medición del retorno como fracción de aire durante una transferencia a 10 MB/s (solo estimaciones de coste por trama, ver siguiente pregunta).

## ¿Cuánto aportaría la agregación (A-MPDU, Block Ack, A-MSDU) a la tasa útil?

### Takeaway
Sin agregación, el coste por trama (preámbulo 36 µs + contención ~102 µs + ACK ~32 µs) limita el flujo a **~42 Mb/s (5,3 MB/s)** a MCS 7; con A-MPDU de 4, 8 y 32 subtramas el modelo da **~82 / 100 / 120 Mb/s (10,2 / 12,5 / 15 MB/s)**. Hoy hay 4 negociaciones ADDBA en la traza larga pero **ningún campo A-MPDU observable en las 14 051 filas**, así que la agregación en el aire no está demostrada: es la palanca de mayor retorno para acercarse a 10 MB/s sin ensanchar el canal, y el coste del retorno (10–30 % del aire según la tasa de los ACK) es el otro sumidero por cuantificar.

### Cited Findings
- Límites de la tarjeta: **A-MSDU máximo 7935 bytes y A-MPDU 65535 bytes**; la negociación actual de filin acepta ADDBA con **hasta 64 posiciones y sin A-MSDU dentro del agregado**. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- En la traza larga: **cuatro solicitudes ADDBA y cuatro respuestas aceptadas** (+0 errores), pero **en las 14 051 filas no aparece el campo A-MPDU en ninguna MPDU de carga**, sin tramas >4096 B ni truncamientos, longitud máxima 1789 B y ~1378 B/MPDU (`rcvmss` 1378): compatible con un segmento grande por MPDU, pero **no prueba ni ausencia ni tamaño del A-MPDU en el aire** (A-MPDU puede entregarse al monitor sin metadato radiotap). — [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- «La presencia del campo A-MPDU tampoco cuantifica el agregado»; `rtw88/rx.c` informa de tasa y ancho pero no encontró activación de `RX_FLAG_AMPDU_DETAILS` en esa ruta. — [crates/filin-rs/RX-METRICS.md](../../crates/filin-rs/RX-METRICS.md)
- El retorno: **~146–172 ACK TCP sin carga por MB** en la traza larga; con NAPI/GRO los ACK del mismo archivo bajaron de **240 524 a 93 006 (−61 %)** y el caudal pasó de ~3,40 a 6,63 MB/s (comparación individual, no aislada). — [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md), [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- Coste por trama de retorno estimado: una MPDU de 116 B ocupa **~180 µs a 6 Mb/s y ~60 µs a 24 Mb/s**; con ~1537 inyecciones/s serían **~277 vs ~92 ms de emisión por segundo**. **La tasa del retorno no es configurable desde filin**: sin estación asociada el descriptor de rtw88 parte de 6 Mb/s y 20 MHz, y `rtw_tx_data_pkt_info_update` no lee la tasa del radiotap. — [crates/filin-rs/RX-METRICS.md](../../crates/filin-rs/RX-METRICS.md)
- A 6 MB/s con segmentos de 1378 B harían falta ~4354 segmentos/s y, con la proporción observada de 0,55 ACK de retorno por segmento, **~2395 respuestas/s**. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- Confirmación distinta de la negociación: «el ACK inmediato 802.11 debe salir de la radio a tiempo SIFS; inyectarlo desde Rust por AF_PACKET no lo sustituye» y hay que comprobar el **Block Ack real** para A-MPDU en ese modo y TID. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Evidencia externa: Owly #62 alcanzó **9–10 MB/s (vídeo) y 11–14 MB/s (PDF)** con MT7921 **PCIe** parcheada, canal 44, monitor activo, anuncio VHT de dos flujos y «cambios de agregación/ retorno»; se cerró sin incorporar y no aísla el efecto del ancho. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md), [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)

### Inferences
- **Modelo de tiempo de aire propio (supuestos: HT40 MCS 7 GI largo = 135 Mb/s, 540 bits por símbolo de 4 µs, preámbulo HT-Mixed 1SS 36 µs, SIFS 16 µs, DIFS 34 µs, backoff medio 67,5 µs (CWmin 15, slot 9 µs), BlockAck ~50 µs, payload TCP 1460 B, sin reintentos, un solo flujo):**

| Agregado | Tiempo por ronda | Tasa útil MAC | Equivalente |
|---|---:|---:|---:|
| 1 subtrama (sin agregar) | ~278 µs | ~42 Mb/s | ~5,3 MB/s |
| A-MPDU N=4 | ~572 µs | ~82 Mb/s | ~10,2 MB/s |
| A-MPDU N=8 | ~935 µs | ~100 Mb/s | ~12,5 MB/s |
| A-MPDU N=32 | ~3128 µs | ~120 Mb/s | ~15,0 MB/s |

  El techo del hardware (65535 B ÷ ~1540 B por subtrama) admite **~42 subtramas**, en línea con N=32. Con ocho subtramas (~12,5 MB/s) ya se cubre la ráfaga de **11,94 MB/s** que exige el patrón rápido con retorno del 10 %; con cuatro (~10,2 MB/s) solo se cubre el caso de retorno despreciable.
- **Presupuesto del retorno a 10 MB/s (propio):** con ~170 ACK/MB (valor observado 146–172), 10 MB/s ⇒ ~1700 ACK/s ⇒ **306 ms/s (30,6 % del aire) si el descriptor emite a 6 Mb/s** o **102 ms/s (10,2 %) a 24 Mb/s**, sin contar todavía el intercambio 802.11 de cada ACK inyectado (la petición radiotap `NOACK` pide omitirlo, pero su efecto real no está verificado). La diferencia entre ambas tasas es literalmente la diferencia entre llegar o no a 10 MB/s con el patrón rápido.
- **Cierre contable con el patrón rápido:** pausas 6,25 % + retorno 10 % ⇒ datos 83,75 % del reloj ⇒ 11,94 MB/s en ráfaga = 95,5 Mb/s = 71 % de 135 Mb/s. El modelo con N=8 da 100 Mb/s: **el objetivo es consistente con A-MPDU de 8+ subtramas, MCS 7 sostenido y retorno a 24 Mb/s; es inalcanzable con retorno a 6 Mb/s (~30 % de aire) o con el patrón lento.**
- El salto de la sexta prueba (−61 % de ACK, +95 % de caudal respecto a la quinta) muestra que **el coste por confirmación ya fue en su momento el factor dominante**, y que GRO/NAPI (agregación en el extremo receptor, no en el aire) fue la palanca que más movió el resultado. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- La coincidencia de que la eficiencia observada en ráfaga (41 % de PHY) caiga entre el modelo sin agregar (42 Mb/s = 31 %) y N=4 (61 %) es **sugestiva de poca agregación en el aire**, pero los huecos de 1–20 ms no descontados dentro de la ráfaga impiden concluirlo.

### Gaps
- **No hay medición del A-MPDU en el aire** (campo radiotap ausente; haría falta captura con segunda radio o activar el metadato en el controlador sin tocar el resto del sistema). Es el dato que decide si la palanca de agregación ya está puesta o no.
- **Tasa real de emisión de los ACK de retorno desconocida** (6 vs 24 Mb/s o intermedia): decide entre 10 % y 30 % del aire y, con ella, la viabilidad de 10 MB/s. El eco TX local no acredita la tasa del aire.
- No está medido si el iPhone mantiene la sesión BlockAck durante AWDL ni cuántas MPDU agrupa por A-MPDU/TID; `block_ack_request` solo confirma que se respondió a la negociación. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- A-MSDU (hasta 7935 B, ~5 segmentos por MPDU) es otra vía sin A-MPDU, pero la ruta actual lo excluye dentro del agregado y no se midió su uso por el emisor.

## ¿Qué opciones tiene VHT80 en 149 y qué ganancia real puede aportar?

### Takeaway
VHT80 1SS MCS 9 da **390/433 Mb/s PHY, ~2,9× el techo de HT40**, y el bloque 149/153/157/161 (centro 155, 5775 MHz) está habilitado en la región `CO` con 80 MHz: es la **única configuración de esta tarjeta cuyo techo (~39 MB/s con los mismos supuestos) supera los 200 Mbps de referencia** y que da margen suficiente para 10 MB/s incluso con el patrón de pausas lento. Pero hoy **no hay ruta demostrada de RX AWDL a 80 MHz en rtw88** (nl80211 exige `VHT_IBSS` y la tarjeta solo anuncia `HT-IBSS`), filin **no anuncia VHT** (sin TLV 17) y las dos candidatas soportadas por Linux (estación asociada + monitor; AP auxiliar) no están verificadas con tráfico AWDL: mientras no se valide RX VHT80 real, **la prioridad documentada es medir dentro de las ráfagas y la agregación**, no ensanchar el canal.

### Cited Findings
- Tasas: VHT80 1SS MCS 9 = **390 Mb/s GI largo / ≈433 Mb/s SGI** frente a **135/150 Mb/s** de HT40 1SS MCS 7. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- El bloque de 80 MHz para el primario 149 es **149/153/157/161, centro 155 (5775 MHz)**; los cuatro canales estaban habilitados y `iw reg get` mostraba `CO` con 80 MHz en ese bloque. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Barrera de la celda ad hoc: [`nl80211_join_ibss`](https://github.com/gregkh/linux/blob/v7.3.4/net/wireless/nl80211.c#L13607-L13627) exige `HT_IBSS` **y** `VHT_IBSS`; en esta máquina `iw phy` lista `HT-IBSS` pero no `VHT-IBSS`, así que un IBSS de 80 MHz devuelve `EINVAL`. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Candidatas soportadas pero **no verificadas con AWDL**: (a) estación USB asociada a un AP en 149/80 + monitor pasivo con la MAC efectiva; (b) AP auxiliar VHT80 en la USB que sustituye al IBSS. Ambas requieren demostrar RX de tramas AWDL, auto-ACK a unicast de un par no asociado y Block Ack; además no se puede ensanchar solo `mon0` mientras el IBSS mantiene su contexto (`EBUSY`). — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- En filin, el TLV 7 (HT) solo se emite en MIF con perfil **1SS** y **no se emite TLV 17** (IEEE 802.11 Container con el IE VHT real); el helper nl80211 pide `20_NOHT` y no sabe pedir ancho 80. Anunciar más de lo que la radio puede recibir puede hacer perder los datos y dejar solo reintentos de ancho menor. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Evidencia externa de que el anuncio cambia al emisor: con el parche de TLV 17, Metroid vio al **Mac pasar de HT40 MCS 15 a VHT80 2SS MCS 8/9**; sus resultados UDP y AirDrop no son equivalentes y no se debe copiar su IE de dos flujos. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Techo publicado de otra pila: Owly #62 (MT7921 **PCIe** parcheada, ch 44, VHT80 2SS, agregación) logró 9–14 MB/s; NekoDrop #256 (RTL8922AE a 80 MHz, Windows, con trabajo de firmware) reportó 176 MB a 33,1 MB/s. Ninguno es rtw88 en Fedora. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md), [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- La tabla de drivers de Owly **no valida `rtw88_8821cu`**, y la RTL8812BU con `rtw88_8822bu` en modo `shared` no fue listada por el iPhone como receptor: asociarse, sincronizar e inyectar no bastan. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- Advertencia del propio análisis: si predominan los silencios periódicos y las esperas de retorno, **ensanchar el canal puede aportar poco o incluso empeorar el resultado**; priorizar VHT80 solo si las ráfagas agotan su tiempo de aire en HT40 con buena señal y retorno sano. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)

### Inferences
- **Ganancia teórica (propio, mismos supuestos de la pregunta 1):** 433 Mb/s × 0,9375 × 0,85 × 0,90 ≈ **310 Mb/s ≈ 38,8 MB/s** de techo con patrón rápido; con patrón lento 433 × 0,6875 × 0,85 × 0,90 ≈ **228 Mb/s ≈ 28,5 MB/s**. Es decir, VHT80 **elimina el techo PHY como restricción en ambos patrones** y deja el límite en pausas + retorno; a la inversa, en HT40 el patrón lento ya hace imposible 10 MB/s (pregunta 2).
- Frente a los 200 Mbps: HT40 1×1 (135–150 Mb/s PHY) **nunca** puede superar esa referencia ni con agregación perfecta, porque su techo bruto está por debajo; **VHT80 es la única opción en esta tarjeta con PHY por encima de 200 Mbps** (433 Mb/s). El «límite realista vs 200 Mbps» de la configuración actual está así en ~48 % del enlace convencional, no en la diferencia de protocolo.
- Si el cuello actual es agregación + retorno (como sugiere la eficiencia de 41 % en ráfaga), la secuencia racional es: **medir A-MPDU y tasa del retorno → corregir esos dos → solo entonces ensanchar**, tal como ordena el plan de ensayos. Saltar a VHT80 con filin sin TLV 17 ni RX validado no solo no aportaría: anunciar una capacidad no soportada puede degradar la recepción.
- Las tres confirmaciones distintas (ACK 802.11 a SIFS, Block Ack real, retorno TCP a tiempo) siguen pendientes en cualquier candidata: **ningún resultado de VHT80 cuenta hasta que las tres se verifiquen en la misma carga**. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)

### Gaps
- No existe demostración (ni en este repo ni en las fuentes revisadas) de **RX AWDL a 80 MHz con rtw88/RTL8821CU** en ninguna de las dos candidatas; falta el ensayo descrito en [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md) §«Cuándo merece la pena».
- Se desconoce si el iPhone elige VHT80 1SS cuando el receptor lo anuncia fielmente: Metroid lo mostró con un Mac y otra pila; Owly #62 con un iPad y MT7921 PCIe; **no con este iPhone/RTL8821CU**.
- No está cuantificado el coste de beaconing/ocupación de un AP auxiliar VHT80 ni si el firmware confirmaría unicast AWDL de un par no asociado en modo AP.
- El efecto de la contención con `wlo1` (asociada a 149/80 en otro PHY, primario compartido 5745 MHz) sobre el tiempo de aire disponible no está medido durante una carga. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md)
