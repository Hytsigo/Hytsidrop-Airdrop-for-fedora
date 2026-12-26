# Pausas AWDL: de 6,63 a 3,86 MB/s

15 de diciembre de 2026 · iPhone 8 → Hytsidrop por RTL8821CU · mismo video de 546 691 545 bytes.

**El envío rápido y los lentos comparten un ciclo de 1,049 s.** En el rápido suele haber un hueco de 71 ms por ciclo; en los lentos se alternan dos, de 135 y 204–205 ms. El exceso de silencio medido explica aproximadamente **dos tercios a tres cuartos** del tiempo adicional. Una secuencia anunciada en una captura posterior encaja con ese patrón, pero las cuatro cargas comparadas no registraron el canal del iPhone durante las pausas ni su asociación al router.

## Cuánto tiempo se pierde

| Carga | `start_ms` del tramo analizado | Duración de carga | MB/s útiles | Huecos >65 ms (de ellos >250 ms) | Suma de huecos | % de la carga | MB/s sin esos huecos¹ |
|---|---:|---:|---:|---:|---:|---:|---:|
| Referencia rápida, GRO 250 µs | 82400–167600 | 82,401 s | 6,63 | 81 (1) | 6,152 s | 7,5 % | 7,17 |
| Tarde, GRO 250 µs | 72900–213900 | 141,312 s | 3,87 | 269 (0) | 45,841 s | 32,4 % | 5,73 |
| Tarde, GRO 500 µs + `rx_radio_joint` | 38300–175300 | 137,123 s | 3,99 | 261 (10) | 45,723 s | 33,3 % | 5,98 |
| Tarde, GRO 500 µs + `rx_radio_joint` | 341400–488600 | 146,110 s | 3,74 | 282 (2) | 48,688 s | 33,3 % | 5,61 |

¹ Bytes del video divididos por la duración de carga menos la suma de huecos. Es una aproximación a la velocidad durante el resto de la carga, no una medida PHY ni una predicción de lo que pasaría al eliminar las pausas.

- Las tres cargas de la tarde promedian **3,86 MB/s** (bytes totales / tiempo total). Frente a la rápida tardaron **58,911 / 54,722 / 63,709 s** más. Al restar los 6,152 s de silencio que ya tenía la rápida, quedan **39,689 / 39,571 / 42,536 s** adicionales de huecos >65 ms: **67 / 72 / 67 %** de la diferencia. Quedan unos **15–21 s** por envío que ese umbral no explica. La tasa del resto de la carga también fue menor.
- `colas.jsonl`: los bloques completos de 30 deltas de `partial_bytes` dieron **3,79–4,00 / 3,74–4,14 / 3,59–3,81 MB/s**, respectivamente. `tcp.jsonl` corrobora una limitación sostenida: la mediana de `tap_MB_s`, al omitir las primeras cinco muestras y las dos de cierre de cada conexión, fue **4,14 / 4,30 / 4,00 MB/s**. Son bytes vistos en el TAP, no bytes únicos escritos. Pasar a 500 µs produjo un resultado algo más rápido y otro más lento que el control a 250 µs; no eliminó el patrón.
- **Método y bordes.** En `target/diagnostico/radio.jsonl` se usa solo el último bloque tras bajar `start_ms` (reinicia en 78600); dentro del rango pedido solo hay filas de 83400 a 166700. En `target/diagnostico/serie10-1797369381/radio.jsonl` el reset que introduce `rx_radio_joint` separa la primera carga de las dos siguientes. Los tramos se localizaron por `colas.jsonl` (`radio_ms`, `partial_bytes`, `gro_ns`) y el flujo sostenido, y se contrastaron con los tres primeros bloques `TCP inicio`/`TCP fin`. Se excluyen conexiones posteriores añadidas a los mismos archivos. Las primeras ventanas de 72900 y 38300 cierran huecos previos de 3,416 y 3,129 s, respectivamente; se excluyen esos dos huecos de arranque y se conserva el resto de cada ventana. La última carga incluye dos huecos de arranque ya dentro del tramo, de 330 y 579 ms: sin ellos son 280 huecos y 47,779 s. La rápida incluye un hueco de cola de 198 ms que termina en 166700 (quitarlo da 80 huecos y 5,954 s). Los relojes de radio y de carga no marcan exactamente los mismos bordes.
- **Cómo reproducir el cómputo.** En cada rango, sumar `rx_gaps.bins[4] + rx_gaps.bins[5]` (índices desde cero: `(65000,250000]` y `(250000,+∞)` µs), con la exclusión de borde indicada. En todas las ventanas contadas hay un solo hueco >65 ms: `rx_gaps.max_us` da su duración exacta en la métrica; se suma el hueco entero, no solo el exceso sobre 65 ms. Se fecha en la ventana de la segunda MPDU. No se suma `sum_us`, que incluye intervalos cortos, ni se imputan ceros a filas ausentes: pueden ser ventanas sin registro, y los huecos entre ellas ya aparecen al reanudarse el flujo. Son tiempos entre lecturas de MPDU con carga TCP en espacio de usuario, no marcas de tiempo en el aire ([semántica](../crates/filin-rs/RX-METRICS.md)).

## Cadencia y coincidencia de canales

Una AW normal son 16 TU (**16,384 ms**); con presencia 4, una EAW ocupa 64 TU (**65,536 ms**). Dieciséis EAW forman un ciclo de **1048,576 ms** ([planificador de filin](../crates/filin-rs/src/lib.rs#L2089), [Stute et al., MobiCom 2018](https://arxiv.org/abs/1808.03156)).

| Carga | Familia corta (mediana; recuento) | Familia larga (mediana; recuento) | Periodo por familia |
|---|---:|---:|---:|
| Rápida | 70,53 ms; 78 | — | 1048,48 ms |
| 250 µs | 135,15 ms; 135 | 204,92 ms; 134 | 1048,56 / 1048,62 ms |
| 500 µs, primera | 135,17 ms; 125 | 204,27 ms; 126 | 1048,58 / 1048,61 ms |
| 500 µs, segunda | 135,38 ms; 140 | 204,36 ms; 139 | 1048,58 / 1048,55 ms |

Familias: `(65,90)` ms en la rápida y `[120,160)` / `[185,230)` ms en las lentas. El periodo es la pendiente de `start_ms` de la ventana de retorno frente al número de ciclo, obtenido redondeando el tiempo desde el primer hueco de esa familia a múltiplos de 1048,576 ms (admite ciclos faltantes). Los decimales muestran el ajuste de muchas observaciones; la fase de un hueco individual solo está localizada en su ventana de 100 ms. En la rápida, 76 de los 77 intervalos sucesivos de la familia caen a 1000 o 1100 ms y uno a 2100 ms. En las lentas, **de corto a largo** el retorno cae en promedio **592–594 ms** después; **de largo a corto**, **454–457 ms**. Es compatible con separaciones de **9 y 7 EAW** (590 y 459 ms), y con silencios de **2 y 3 EAW**, frente a **1 EAW** en la rápida. Los pocos ms extra por hueco pueden incluir guardas o el tiempo hasta que vuelve a llegar carga. El ritmo es mucho más próximo al ciclo AWDL que a un temporizador de 1 s o al de GRO de 250/500 µs.

**Hay una secuencia candidata, no una identificación.** Los tres envíos de la tabla no tienen `active_sequences`. Como comprobación separada, en las primeras 126 filas con ese campo tras el siguiente reinicio (líneas 831–956 de `colas.jsonl`), la secuencia `149,149,149,149,149,149,2,2,6,149,149,149,149,149,2,2` aparece en las 106 muestras que tienen archivo parcial. Para un receptor fijo en 149 deja bloques sin coincidencia en las ranuras 14–15 y 6–8 (índices desde cero): perdería **5 de 16 EAW** frente a **1 de 16** para una secuencia con 15 ranuras 149 y una 6, también vista en ese registro posterior. Los regresos serían a las ranuras 0 y 9: tanto las longitudes como las separaciones encajan. Pero [`active_sequences`](../tools/medir_colas.py#L64) recoge todos los pares vistos en el último segundo sin identidad ni fase, y había varias secuencias a la vez. No se puede atribuir la secuencia candidata al iPhone de las cuatro cargas, ni interpretar `2` como la red del router o como sintonía verificada. Incluso una secuencia correctamente atribuida describe disponibilidad **anunciada**, no ocupación efectiva del canal.

**La red de infraestructura puede influir de dos maneras.** El iPhone puede reservar tiempo para su AP o volver a otro canal cuando no está disponible para AWDL; además, un AP cocanal disputa tiempo de aire aunque el iPhone siga sintonizado en 149. En la lectura local actual (`ip route show default`, `iw dev`), la ruta de Internet va por `wlo1`, en un PHY separado del USB; el AP del PC tiene primario 149/80 MHz y `awdlibss0` está en 149/40 MHz. Hay solapamiento RF, pero el PC no necesita alternar su propia radio AWDL con su enlace al router. Si el iPhone estaba en ese mismo AP, compartir primario tampoco obliga por sí solo a retunar; si estaba en otra banda o canal, sí podría salir de 149. Esa lectura local no reconstruye la asociación del iPhone ni el uso de aire histórico. Para distinguir asociación, contención y secuencia AWDL hace falta medir durante un envío controlado.

**El sentido de retorno también importa.** Con `-F` la radio USB queda fija y filin retiene unicast cuando no ha oído al par en 16,384 ms ([criterio](../crates/filin-rs/src/lib.rs#L2055)). La suma de retención clasificada `awdl` pasó de **3,97 s** a **40,44 / 39,76 / 42,11 s**, coherente con perder contacto o con realimentación por ACK tardíos; no mide directamente el canal del teléfono ni se suma a los huecos RX. La ocupación del socket fue ≥90 % en 138/139, 135/136 y 143/144 muestras con parcial, con 64 KiB en las tres; la referencia ya daba 79/83. No aumentaron los descartes TX de `awdl0` entre las muestras parciales de las cargas lentas. Los Retry fueron **1,87 %** en la rápida y **1,74 / 1,87 / 2,05 %** en las lentas, con HT MCS 7 en más del 98 % de las MPDU en las cuatro. En los tramos con `rx_radio_joint`, las MPDU etiquetadas 20 MHz son todas sin señal y las de 40 MHz todas con señal (**397 150 / 48 662** y **403 568 / 49 406**, respectivamente). Eso apunta al sesgo del descriptor descrito en [RX-METRICS](../crates/filin-rs/RX-METRICS.md#cómo-interpretar-el-ancho-en-rtl8821cu); no acredita una caída de HT40 a HT20 ni dice en qué canal estaba el emisor cuando no se recibía nada.

## Siguiente ensayo: quitar solo la asociación Wi‑Fi del iPhone

1. **A:** conectar el iPhone 8 a su red habitual; anotar SSID/AP y primario si se pueden verificar en el router. Usar el original ya descargado en Fotos, misma posición, mismo receptor USB en 149 HT40+, mismo binario y GRO a 250 µs en todas las pasadas. Mantener `wlo1` conectado y verificar la ruta por defecto y el acceso a Internet desde el PC al principio y al final. No cambiar el router, sus canales ni el perfil del receptor.
2. **B:** en el iPhone, tocar Wi‑Fi en el **Centro de control** para desconectarlo temporalmente del AP. Verificar que no se asocia a otra red y que el receptor sigue apareciendo por AirDrop; dejar Bluetooth como estaba. [Apple confirma](https://support.apple.com/en-us/102412) que este botón conserva Wi‑Fi para AirDrop. No apagar Wi‑Fi en Ajustes ni usar modo avión. Después de B, volver a tocar el botón y verificar que regresa al mismo AP. Si B pierde descubrimiento, reconectar y registrar el resultado; no es una medición de caudal.
3. Hacer **A/B/A** como criba y completar tres cargas por condición, alternadas, si B produce un cambio. Registrar tiempo de carga, SHA-256, huecos >65 ms por ciclo y porcentaje de silencio, más caudal sin huecos, retenciones `awdl` y `would_block`, y Retry. Si se dispone de una radio pasiva adicional, observar las tramas de sincronización del emisor y vincular en memoria el par de la secuencia con el origen de los datos de la misma carga; alinear fase EAW y final de los huecos con marcas de captura. Una segunda escucha en el primario del AP, si difiere de 149, puede comprobar si el teléfono está allí durante el silencio. No usar `wlo1` para capturar ni publicar direcciones o payload.
4. **Criterio:** si en B desaparece o se acorta el doble hueco, baja la fracción de silencio y mejora la mediana de MB/s, y A recupera el patrón, la asociación al AP contribuye a la caída. Distinguir salto de canal de contención requiere verificar fase y actividad RF. Si el patrón sigue en B, priorizar la disponibilidad AWDL propia del teléfono y los ACK de retorno; si sube el caudal sin moverse las pausas, buscar la mejora dentro de las ráfagas antes de atribuirla a la secuencia.

### Control posterior al reinicio, 16:33

546 691 545 bytes en 143,766 s (3,80 MB/s), SHA-256 idéntico al de referencia.
En 141 de 141 muestras con parcial apareció la secuencia candidata con cinco
ranuras fuera de 149, junto con otros pares. Las 273 ventanas con huecos de
65 a 250 ms mostraron 138 máximos en la familia corta y 135 en la larga.
Los máximos suman 46,507 s. La asociación del iPhone al AP en este control
se presupone por las instrucciones de la prueba y no se verificó desde el PC.
La ruta del PC sigue por wlo1. Pendiente ensayo B.

### Ensayo B, 16:37

Tras pedir desconectar el iPhone del AP desde el Centro de control, el
mismo archivo llegó en 100,190 s (5,46 MB/s), SHA-256 idéntico. En ventanas
desde 1,1 s antes de la primera muestra parcial hasta 1,1 s después de la
última, la suma de los máximos de huecos de 65 a 250 ms pasó de 46,37 s
en A a 6,87 s en B. De 96 ventanas con estos huecos, 94 tuvieron máximo
inferior a 90 ms. La reducción de 39,50 s coincide con gran parte de los
43,58 s ahorrados. Se observó una secuencia con 15 ranuras 149 y una 6.
Hay varios pares y no se identifica al emisor. Sin nuevos descartes TX en
awdl0 durante el parcial. Repetir A con el mismo AP antes de atribuir
causalidad. La desconexión es una prueba diagnóstica temporal.

### Repetición A, 16:42

Tras pedir reconectar el teléfono, 546 691 545 bytes en 131,567 s
(4,16 MB/s) y el mismo SHA-256. En 129 muestras parciales hubo 127 con
alguna secuencia de 11 ranuras en 149, frente a 0 de 99 en B y 141 de
141 en A inicial. Usando el mismo margen de 1,1 s, 248 ventanas tuvieron
huecos de 65 a 250 ms, 123 máximos de la familia corta y 124 de la larga.
Suma de máximos de 41,91 s y cero descartes TX nuevos de awdl0 entre
muestras parciales. El retorno del doble hueco respalda la relación con
la asociación del teléfono. Falta verificar su canal efectivo. El PC
permaneció en 149 por wlo1 y el USB mantuvo GRO a 250 µs.

### Recepción del iPhone 14, variante sin confirmar, 17:06

844 290 648 bytes anunciados y guardados en 123,827 s (6,82 MB/s).
El archivo es HEVC 1080p de 588,12 s, distinto del HEVC 4K de 81,39 s.
No es un control directo del modelo de teléfono. En 121 de 122 muestras
parciales hubo una secuencia con 15 ranuras en 149. Los máximos de los
117 intervalos con huecos de 65 a 250 ms sumaron 8,43 s. En 113 casos
fueron inferiores a 90 ms. Sin descartes TX nuevos en awdl0 durante el
parcial. Se mantuvo 149 HT40+, sin activar VHT80. Verificar la asociación
del emisor antes de atribuir las diferencias al teléfono.
