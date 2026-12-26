# Hytsidrop · Cómo acercarse a 6 MB/s desde Fotos

Investigación del 15 de diciembre de 2026. Dirección de interés **iPhone → PC**. Se conserva **Fotos → Compartir → AirDrop → PC** y la aprobación local. No se necesita instalar nada en el teléfono. Esta investigación no cambia el receptor ni activa servicios de red.

## Decisión

Probaría primero la Realtek que ya funciona. Hay margen teórico a 40 MHz y dos mecanismos que podrían estar gastando tiempo de radio durante los videos largos. El PC puede estar devolviendo muchas confirmaciones TCP lentas y puede estar entregando a TCP paquetes que todavía se están reordenando en el enlace inalámbrico. Falta medir ambos durante una transferencia real. **No encontré una demostración pública verificable de 6 MB/s sostenidos desde un iPhone a una RTL8821CU con este controlador y modo de radio.**

Para una decisión de compra, exigiría una prueba de al menos 1 GB con el mismo chipset, controlador, sistema operativo y dirección de envío. Un resultado con una foto, un router o un envío desde el PC responde a otra pregunta.

## 1. Punto de partida

Los registros locales de Hytsidrop contienen el tamaño guardado y el tiempo desde el inicio de la recepción HTTP hasta terminar de guardar. Se excluyen la preparación en Fotos, el descubrimiento y la espera de aprobación. Se usan MB y GB decimales. Para reproducir el cálculo, dividir bytes entre milisegundos y luego entre 1000.

| Muestra | Bytes | Segundos | MB/s |
|---|---:|---:|---:|
| Video largo, antes de activar Block Ack | 4 987 901 292 | 2109,745 | 2,364 |
| Video corto, iPhone 14 Pro Max, Block Ack activado | 254 503 278 | 62,877 | 4,048 |
| Video largo repetido, iPhone 8 según la prueba, Block Ack activado | 4 987 901 292 | 1461,863 | 3,412 |

Los dos videos largos coincidieron byte por byte. El registro identifica al remitente por nombre declarado y no certifica el modelo. La segunda recepción larga fue un 44,3 % más rápida y tardó un 30,7 % menos. Cambiaron las condiciones y posiblemente el emisor. Es una asociación, no una medición aislada de la ganancia de Block Ack. La muestra corta tampoco demuestra que el 14 vaya a sostener 4,05 MB/s durante media hora.

| Tamaño | A 3,412 MB/s | A 6 MB/s |
|---|---:|---:|
| Video de prueba de 4,99 GB | 24 min 22 s | 13 min 51 s |
| 10 GB | 48 min 51 s | 27 min 47 s |
| 15 GB | 73 min 16 s | 41 min 40 s |

Son proyecciones a velocidad constante salvo la recepción larga ya medida. Llegar a 6 MB/s desde la referencia larga exige un **75,8 % adicional**. Para 15 GB en 15 minutos harían falta 16,67 MB/s sostenidos. Conviene separar esas dos metas.

### Control local sin Wi-Fi

Hice seis envíos sintéticos de 64 MiB en este equipo. [El ensayo reproducible](ensayo-local.py) crea una copia temporal del código de prueba en target, usa un puerto efímero en 127.0.0.1, envía Ask y Upload sobre TLS y comprueba igualdad exacta de los bytes guardados. Usa el receptor por bloques, CPIO, HTTP chunked, DVZIP en bloques de 128 KiB y sincronización del archivo. Las seis verificaciones pasaron.

| Bloques DVZIP | Tres mediciones en MB/s | Mediana |
|---|---|---:|
| Almacenados sin compresión | 472,32 · 437,92 · 449,54 | 449,54 |
| zlib sobre datos aleatorios | 218,17 · 63,25 · 149,15 | 149,15 |

La medición incluye conexión, negociación, envío, recepción y cierre. Se preparan los bloques antes de arrancar el cronómetro y se compara el contenido al terminar. No reproduce las pausas del teléfono, la interfaz virtual, el programa de radio, el USB ni una escritura continua de 15 GB. Incluso la pasada más lenta superó diez veces la meta. Por eso priorizaría radio y transporte antes de optimizar TLS, eliminar la sincronización del disco o modificar la compresión. Tampoco usaría la prueba previa de 15 GB sintéticos como prueba de compatibilidad de ese tamaño con iOS.

Ejecutar desde la raíz con las dependencias de Cargo ya disponibles. Usa compilación release independiente y varios cientos de MB temporales. Depende del nombre y estructura del test Rust actual.

```sh
python3 docs/ensayo-local.py
```

## 2. Lo que permite el equipo

- Fedora 43, Linux 7.3.4-100.fc43.x86_64, controlador rtw88_8821cu, firmware 24.11.0, dispositivo USB 0bda:c811. USB negoció 480 Mb/s y la gestión de energía estaba activa sin suspensión de la interfaz durante la consulta. El caudal nominal del bus supera la meta de 48 Mb/s. Sigue siendo posible que influyan la latencia USB y la profundidad de las colas.
- La radio externa ofrece un flujo espacial, HT20/40, intervalo de guarda corto, MCS 0–7, tamaño máximo A-MSDU 7935 bytes y A-MPDU 65535 bytes. La celda auxiliar está en 149, 5745 MHz, HT40+, centro 5755 MHz. La interna está conectada a su punto de acceso en 149 a 80 MHz. Eso no revela el canal al que está asociado cada teléfono ni el ancho que usa para cada trama.
- El anuncio de Hytsidrop contiene HT de un flujo en TLV 7 de las tramas MIF. No anuncia VHT en TLV 17. En el mejor caso HT40 MCS 7 de un flujo ofrece 135 o 150 Mb/s según intervalo de guarda. A 20 MHz son 65 o 72,2 Mb/s. Ver [cálculo de tasas en Linux](https://github.com/torvalds/linux/blob/v7.3/net/wireless/util.c#L1377-L1406). Ninguna es una lectura de la tasa del iPhone durante el video.
- A 150 Mb/s, 6 MB/s útiles requieren aprovechar el 32 % de la tasa física de manera sostenida. A 72,2 Mb/s requieren el 66,5 %. Si solo se compartiese la mitad del tiempo de canal, incluso 72,2 Mb/s sin ninguna otra sobrecarga resultarían insuficientes. A 150 Mb/s y 50 % del tiempo compartido haría falta una eficiencia restante del 64 %. Por eso importan tanto las pausas como la modulación.
- **No basta con poner 80 MHz en el script.** La tarjeta ofrece VHT80 en modos normales. En esta máquina iw indica HT-IBSS y no muestra VHT-IBSS. [Linux comprueba ambos requisitos](https://github.com/gregkh/linux/blob/v7.3.4/net/wireless/nl80211.c#L13607-L13627) para aceptar una celda ad hoc a 80 MHz. Además, anunciar una capacidad que la radio todavía no puede recibir puede hacer que el iPhone deje de ser visible o solo lleguen reintentos. No probé a retunear la tarjeta.
- [Apple describe el enlace directo](https://support.apple.com/es-es/guide/security/sec2261183f4/web). La [investigación de Stute, Kreitschmann y Hollick](https://arxiv.org/abs/1808.03156), §7.5 y figura 15, midió TCP sobre AWDL entre Mac y estudió el coste de alternar canales. No es un benchmark de Fotos en estos iPhone. Que el router comparta canal puede mejorar la coincidencia de horarios o aumentar la contienda. No significa que el video pase por el router. No encontré un mecanismo documentado para ordenar desde el receptor Linux que Fotos cambie una conexión AirDrop ya iniciada a una conexión LAN.

## 3. Qué falta en el programa y por qué importa

### Confirmaciones y orden de llegada

Hay dos niveles. Block Ack confirma por radio grupos de tramas. Los ACK de TCP confirman al emisor los bytes que ha recibido el sistema operativo. Pueden coexistir y consumir tiempo de radio por separado.

1. [El código de radio](../crates/filin-rs/src/lib.rs) en `block_ack_request` responde a ADDBA a dispositivos conocidos, con hasta 64 posiciones y sin A-MSDU dentro del agregado. Los registros confirman respuestas enviadas. No confirman por sí solos la duración de la sesión, el número de tramas agrupadas ni la reacción del firmware. [rtw88](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/mac80211.c#L636-L665) trata RX_START/RX_STOP sin programación explícita en esa función. Esto tampoco demuestra que el hardware carezca de soporte.
2. En `decapsulate_rx_data` se conserva el origen y se devuelve Ethernet. El bucle escribe enseguida en TAP. No hay ventana propia por emisor y prioridad (TID) para reordenar, retirar duplicados o procesar BAR/DELBA. [mac80211](https://github.com/gregkh/linux/blob/v7.3.4/net/mac80211/rx.c#L5717) ofrece la copia al monitor antes del [reordenamiento de la vía normal](https://github.com/gregkh/linux/blob/v7.3.4/net/mac80211/rx.c#L4318). Un hueco breve puede provocar ACK duplicados y retransmisiones. En una instantánea de la primera transferencia, antes de Block Ack, ss mostraba 2613 paquetes fuera de orden entre 1 529 789 segmentos de datos. Es aproximadamente 0,17 % y no describe la segunda prueba. Hay que medir con Block Ack activo antes de priorizar este trabajo.
3. [El servidor](../crates/luftlift-rs/src/server.rs) reactiva `TCP_QUICKACK` tras cada lectura. Esto ayuda a contestar antes de que el teléfono deje el canal. [Linux explica que el ajuste es transitorio](https://man7.org/linux/man-pages/man7/tcp.7.html). En una muestra anterior a Block Ack hubo unos 0,55 segmentos salientes por segmento de datos entrante. Incluye tráfico de control. No es una medición directa de ACK por radio.
4. En 5 GHz se usa `build_tx_header_no_rate`. [El controlador rtw88](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/tx.c#L346-L405) parte de 6 Mb/s y 20 MHz en el descriptor de datos si falta la estación asociada. No sabemos qué tasa acabó utilizando el firmware. En reposo la celda auxiliar no tenía estaciones registradas. No se debe extrapolar la velocidad del Wi-Fi interno a las respuestas de la tarjeta externa.
5. **Estimación para decidir qué medir.** Con segmentos de 1378 bytes harían falta unos 4354 segmentos/s a 6 MB/s. Si se mantuviera la proporción de 0,55, serían unas 2395 respuestas/s. Una trama de ejemplo de 116 bytes a 6 Mb/s consumiría el 37 % de un segundo solo en serialización, frente al 9 % a 24 Mb/s. Faltan preámbulos, contienda y posibles reintentos. Es un escenario hipotético que motiva medir el retorno. No demuestra que se esté transmitiendo a 6 Mb/s ni que se pueda recuperar toda la diferencia.
6. `fixed_send_decision` exige haber oído al par en los últimos 16,384 ms. Un único `pending_tx` retenido desactiva temporalmente la lectura de TAP. Conviene contar las retenciones, sus percentiles y a qué dispositivo pertenecen. Esperar a otro teléfono podría frenar el flujo activo. Evitar una reducción indiscriminada de ACK. [RFC 3449, §5](https://www.rfc-editor.org/rfc/rfc3449) y [RFC 5681, §4.2](https://www.rfc-editor.org/rfc/rfc5681#section-4.2) explican los riesgos para la recuperación de pérdidas y el ritmo de envío.

### Búferes, radio y controlador

- La lectura individual de `wlan_buf` tiene 4096 bytes y usa `recv` sin `MSG_TRUNC`. El perfil HT 0x196e lleva el [bit de A-MSDU grande](https://github.com/torvalds/linux/blob/v7.3/include/linux/ieee80211-ht.h#L144). Linux admite [paquetes mayores en el controlador USB](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/usb.c#L610-L679). Una trama individual grande más radiotap podría truncarse. Un A-MPDU de 64 KiB no implica una lectura de 64 KiB, pues normalmente se entregan sus MPDU por separado. En la negociación actual se excluye A-MSDU dentro de A-MPDU. El límite de 4096 es una debilidad comprobable, pero aún no hay evidencia de que afectase a estos envíos. Medir con [MSG_TRUNC](https://man7.org/linux/man-pages/man7/packet.7.html), comprobar límites antes de indexar y probar 16 KiB.
- Es distinto del búfer de cola. El socket solicita 4 MiB y `ss -0 -amn` mostró 8 MiB contabilizados, coherente con [SO_RCVBUF de Linux](https://man7.org/linux/man-pages/man7/socket.7.html). El bucle procesa hasta 32 tramas por tanda. Si TAP devuelve WouldBlock se pierde esa trama. Contar pérdidas por etapa antes de cambiar a recvmmsg o PACKET_MMAP.
- El registro del kernel mostró **un** aviso de informe TX de firmware ausente en cada transferencia larga. En dos intervalos de diez minutos sin esas cargas mostró 109 y 102. [El temporizador de rtw88](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/tx.c#L179-L216) se rearma al encolar. Un aviso no equivale a un paquete perdido y el tráfico continuo puede aplazar la purga. No atribuiría el límite a esos avisos. Revisaría colas, memoria y errores de envío durante varios minutos.
- El [agrupamiento USB de rtw88](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/usb.c#L884-L945) es distinto de A-MPDU. El 8821C sigue la ruta v1. No trasladaría a este chip parámetros de la ruta v2. Fuentes de Linux de referencia, no una certificación de que Fedora aplique exactamente los mismos parches.

## 4. Experimentos publicados y qué se puede trasladar

Son informes de sus autores en otros sistemas. No se reprodujeron aquí. Varias propuestas de Owly pertenecen a una implementación anterior y se cerraron tras una reescritura. En cada caso importa tanto el resultado como el contexto.

| Fuente primaria | Resultado comunicado | Aplicación a Hytsidrop |
|---|---|---|
| [Owly #58](https://github.com/t4t5/owly/pull/58) | MT7612U, 149, HT40, iPhone → PC. Video de 30 MB de 47 a 14 s al responder ADDBA. | Respalda mantener Block Ack como referencia. Ese resultado de unos 2,14 MB/s no justifica comprar esa tarjeta para superar 6. |
| [Owly #59](https://github.com/t4t5/owly/pull/59) | En el ensayo con reordenamiento, duplicados TCP de 646 a 7 y ACK inyectados de 12 250 a 7020. La duración siguió en 14 s. Una pasada por condición. | Implementarlo si hay huecos recuperables o muchos duplicados. El porcentaje de ACK ahorrados no es un porcentaje de velocidad ganada. |
| [Owly #62](https://github.com/t4t5/owly/pull/62) | MT7921 **PCIe** con controlador parcheado, canal 44, dos flujos, VHT80, agregación y reordenamiento. iPad → PC, 30,4 MB a 9–10 MB/s. PDF de 71,3 MB a 11–14 MB/s. | Evidencia de que es viable superar 6 en Linux bajo otras condiciones. No aísla cambios, usa un iPad cerca y no ensaya videos largos. No extrapolar a MT7921AU USB. |
| [Owly #169](https://github.com/t4t5/owly/pull/169) | MT7612U, iPhone → PC, de 0,47 a 2,3 MB/s al recibir en 40 MHz. A 20 solo oía parte de los reintentos. | Nuestra celda ya tiene 40 MHz. Comprobar lo recibido, no volver a contabilizar la misma mejora. |
| [Owly #156](https://github.com/t4t5/owly/pull/156) y [verificación independiente](https://github.com/t4t5/owly/pull/131#issuecomment-7300074260) | RTL8812BU. Separar el identificador de la celda auxiliar evitó que el iPhone perdiera su Wi-Fi. Con 40 MHz, 107 MB en 60 s frente a 238 s en el informe inicial. | Conservar la separación que ya nos funciona. No atribuir toda la mejora a un único parámetro. |
| [Owly #131](https://github.com/t4t5/owly/pull/131) | RTL8812BU **PC → iPhone**, de 0,38 a 3,7 MB/s con control de tasa, reintentos y programación de envíos. | Es la dirección inversa. Interesa para el retorno de ACK. Su MCS 15 requiere dos flujos. No copiar parámetros fijos ni tocar registros globales en la Realtek de un flujo. |
| [NekoDrop #302](https://github.com/zheznanohana/nekodrop/issues/302) | Windows, RTL8922AE, iPhone 15, PC → teléfono. Al cambiar el AP entre 149 y 44 variaron las ventanas compartidas y el rendimiento, aun con modulación parecida. | Medir la secuencia real de cada teléfono. [Owly #82](https://github.com/t4t5/owly/issues/82) describe que el teléfono puede adaptar su secuencia durante el envío. No hay un canal óptimo universal. |
| [NekoDrop #256](https://github.com/zheznanohana/nekodrop/pull/256) | iPhone → Windows con RTL8922AE a 80 MHz, 176 MB a 33,1 MB/s. Incluye trabajo específico de firmware, controlador y reordenamiento. | Demuestra margen del protocolo en otra arquitectura. No es un resultado de rtw88 ni una recomendación de compra para Fedora. |
| [Metroid AirDrop](https://github.com/namvunhatle/metroid-airdrop/blob/main/docs/SPEED.md) | El anuncio VHT en el contenedor 17 cambió la tasa del Mac emisor. Las medidas de UDP y AirDrop dieron resultados diferentes. | Estudiar a largo plazo una radio capaz de VHT80 en el modo utilizado. No basta con copiar el anuncio de dos flujos. |

Para reproducir la revisión de Owly, consulté la [especificación AWDL-13 a 15](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/docs/SPEC.md), sus [notas de implementación](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/docs/implementation.md) y la [tabla de controladores](https://github.com/t4t5/owly/blob/b611c3024924cf9fa20a048dfeaaafd3ce1e39c2/crates/owly-radio/drivers.toml). Las propuestas enlazadas no están necesariamente integradas en esa versión.

## 5. Orden de las próximas pruebas

### A. Medir sin modificar la transferencia

Primero recopilar contadores en memoria, agrupados por segundo o por intervalo más corto para las ráfagas. Limitar el análisis a datos del par de la transferencia. No almacenar contenido, direcciones personales, cabeceras HTTP, claves ni capturas completas. En este equipo los registros de depuración de solicitudes pueden incluir identificadores. No publicarlos en bruto.

| Pregunta | Medición prevista | Decisión |
|---|---|---|
| ¿El teléfono transmite por ráfagas y desaparece? | Distribución del tiempo entre tramas, huecos mayores de 20, 65 y 250 ms, secuencia de canales del par en /peers y bytes por intervalos de 100 ms. | Si durante las ráfagas se superan 6 MB/s pero hay silencios repetitivos, priorizar coincidencia de canales y tiempo de espera de las respuestas. No confundir la secuencia anunciada con tiempo de radio observado. |
| ¿La tasa del iPhone cae? | Histograma de MCS, ancho, intervalo de guarda, potencia y bit Retry para datos entrantes. Separar las primeras transmisiones de los reintentos. | Si predominan tasas bajas, probar posición del USB, distancia y señal antes de tocar TCP. |
| ¿Se agrupan realmente las tramas? | ADDBA, DELBA, BAR, identificador A-MPDU cuando exista, tamaño y número de subtramas A-MSDU, secuencias por TID y duplicados. | Si hay huecos que se rellenan en pocos ms, ensayar reordenamiento. Si faltan datos de radio, registrar desconocido. |
| ¿El PC llega a tiempo al contestar? | Entradas y salidas de TAP, número de ACK sin datos, esperas de pending_tx, errores y ocupación de colas. Comparar tiempo hasta inyección y tiempo real en el aire si se cuenta con otra radio. | Si la cola de retorno se acumula, probar su programación y tasa antes de más cambios en el receptor de archivos. |
| ¿Hay pérdidas internas? | Longitud real y truncamientos, errores de análisis, descartes de AF_PACKET y TAP, CPU por hilo, bytes del socket, avance escrito y tiempo de sync_data. | Corregir el punto concreto que descarte o retenga datos. Una cola vacía observada una vez no descarta congestión intermitente. |

El analizador de radiotap actual conoce tamaños de campos 19–21, pero no conserva sus valores. Al añadir métricas, respetar los bits de validez de [MCS](https://www.radiotap.org/fields/MCS.html), [A-MPDU](https://www.radiotap.org/fields/A-MPDU%20status.html) y [VHT](https://www.radiotap.org/fields/VHT.html). [rtw88/rx.c](https://github.com/gregkh/linux/blob/v7.3.4/drivers/net/wireless/realtek/rtw88/rx.c#L216-L251) informa de tasa y ancho, pero no encontré activación de RX_FLAG_AMPDU_DETAILS en esa ruta. [mac80211](https://github.com/gregkh/linux/blob/v7.3.4/net/mac80211/rx.c#L519-L526) condiciona el campo a esa marca. Un eco local de la trama enviada tampoco acredita la tasa real elegida por el firmware.

### B. Cambiar una variable por vez

1. **Referencia y entorno.** Un archivo ya disponible, de 250 a 500 MB, tres veces con el iPhone 8 y luego con el 14, comparando cada teléfono consigo mismo. Usar el mismo original, misma posición, pantalla y actividad de red similares. Registrar si cambia el tamaño o el códec. Probar por separado el USB despejado y a 1–2 m en línea de vista. Mantener Wi-Fi y Bluetooth encendidos.
2. **Canal compartido.** Mantener 149 HT40+ y el BSSID auxiliar separado. Comprobar si el iPhone utiliza el mismo punto de acceso de 5 GHz. Como contraste temporal, probar el teléfono sin asociación al router pero con Wi-Fi encendido si el original está disponible localmente. Si las secuencias lo justifican, probar el 44 entre sesiones respetando la regulación. No cambiar el router de toda la casa ni interrumpir Internet en el PC.
3. **Recepción íntegra y reordenamiento.** Medir primero los truncamientos. Si aparecen, ampliar la lectura individual y repetir. Después, si procede, probar una ventana por par y TID solo al negociar ADDBA. Conservar juntas las subtramas de la misma secuencia, manejar vuelta de 4095 a 0, BAR, DELBA, reinicios y huecos que nunca se completan. Probar esperas acotadas y comparar contra entrega inmediata. Medir latencia y archivos completos además del caudal.
4. **Retorno.** Si aparecen esperas, separar la cola por dispositivo y priorizar las confirmaciones de la transferencia frente a tráfico accesorio. Conservar las respuestas de descubrimiento y el final de la transferencia. Después comparar QUICKACK actual frente a una variante que lo conserve en el inicio y final y permita la política normal de Linux en el cuerpo. No eliminar a mano ACK duplicados, SACK o actualizaciones de ventana. Si se confirma tasa de retorno baja, estudiar primero una prueba reversible de tasa moderada y de un solo flujo. El programa no debe alterar la tarjeta interna.
5. **Solo con evidencia de techo físico.** Evaluar otra radio o ruta del controlador capaz de VHT80, anuncio VHT fiel a la tarjeta y Block Ack real. La opción más documentada para superar 6 en Linux fue otro hardware con parches en PCIe. No compraría una USB basándome en resultados de esa PCIe. Tampoco haría depender la experiencia diaria de cambiar ajustes en el teléfono.

### C. Cómo aceptar o rechazar una mejora

- Alternar A y B para reducir el efecto del orden. En la fase exploratoria, tres muestras por variante y teléfono. Repetir si hay mucha dispersión. Evitar comparar dos versiones que cambien a la vez banda, códec y Block Ack.
- Para la prueba larga, repetir la variante ganadora con el video de 4,99 GB. A 6 MB/s debe terminar en **831,32 s o menos**, desde Upload hasta el guardado, sin pausas manuales. Para afirmar que es estable exigiría tres recepciones largas por modelo, mediana de al menos 6 MB/s y publicación del mínimo y máximo. Una única cifra de la barra no basta.
- Registrar por separado el tiempo desde tocar Compartir hasta que llega la solicitud. Validar duración, resolución y sonido. Comparar una huella del archivo cuando el origen es exactamente el mismo. Si Fotos vuelve a procesarlo, una huella distinta no prueba corrupción.
- Descartar ajustes que empeoren la visibilidad de cualquiera de los teléfonos, interrumpan Internet, obliguen a abrir otra aplicación, provoquen pérdida de archivos o dejen de solicitar aprobación. Volver al perfil actual entre ensayos. Probar después un archivo individual mayor de 8 GiB de forma independiente, porque la extensión de archivo usada por iOS todavía debe verificarse.

**Siguiente paso recomendado.** Instrumentación pasiva con un solo video del iPhone 8. Si las ráfagas ya son rápidas, atacar las pausas. Si son lentas incluso con señal buena, revisar la agregación y el coste del retorno. Así la primera modificación de rendimiento responde a una medición y conserva el uso diario de AirDrop.

### Diagnóstico de recepción del 15 de diciembre de 2026

Desde la raíz, ejecutar `python3 -B -m unittest tools.test_medir_tcp` y luego
`python3 -B tools/medir_tcp.py`. Detener con Ctrl+C. Para la sesión temporal
de dos horas consultar `journalctl --user -u hytsidrop-medicion -o cat`.
El medidor no guarda nombres, direcciones ni contenido.

* Una conexión TLS local al puerto 8771 en la dirección de awdl0 confirmó
  que ss devuelve los seis contadores esperados. No pasó por la radio.
* El test de tiempo simulado aporta 600 000 bytes cada 100 ms y recupera
  6 MB/s. Es una calibración del cálculo. La cifra real debe calcularse
  con el tamaño final del video dividido por el tiempo de carga.
* Con datagramas locales de 1500 a 11 600 bytes, recvmsg con 4096 bytes
  marcó MSG_TRUNC a partir de 4097. Con 16 KiB recibió todos íntegros.
  Queda por medir si el controlador entrega tramas de ese tamaño.

El muestreo empieza al detectar al menos 64 KiB en medio segundo y una
única conexión establecida en awdl0 al puerto 8771. Cada registro contiene
diez intervalos de aproximadamente 100 ms. tap_MB_s incluye cabeceras y
otro tráfico de la interfaz. tcp_delta.bytes_received corresponde a TCP,
incluido TLS. Si faltan datos TCP no se deben interpretar como ceros.
rcv_ooopack cuenta segmentos fuera de orden y por sí solo no confirma pérdidas.
Los extremos de la transferencia pueden quedar fuera del muestreo.

Para comparar, usar el mismo video del mismo teléfono a igual distancia,
con el USB en el mismo puerto y Block Ack activo. Repetir tres veces por
configuración y comparar medianas, pausas y tamaño final. Separar el tiempo
de preparación en Fotos y la espera de aceptación. Si aparecen pausas
periódicas, contrastarlas con los intervalos de disponibilidad AWDL.
Si aumenta el desorden TCP, contrastarlo con reintentos de radio antes de
cambiar cómo se entregan las tramas. Repetir por separado en el otro iPhone.

### Primera medición con telemetría de radio, 15 de diciembre

Carga de las 10:54:42 (hora de Bogotá), 546 691 545 bytes anunciados y
guardados en 175,192 s, 3,12 MB/s. ffprobe reconoce HEVC y AAC, 81,39 s.
El tamaño coincide, aunque no disponemos del hash de origen. El registro
identifica al emisor como iPhone sin especificar modelo.

En las 1751 ventanas de 100 ms entre 676900 y 851900 ms se observaron
464 347 tramas con datos TCP, 8754 con Retry. Longitud máxima del monitor
1589 bytes, sin truncamientos, descartes AF_PACKET registrados ni errores
de escritura TAP. El controlador informó 20 MHz en 396 793 tramas y 40 MHz
en 67 554. Los anchos se mezclan dentro de las ventanas.

El retorno tuvo 247 050 ACK sin datos, 247 051 inyecciones aceptadas y
457 052 intentos con error. Un mismo ACK puede fallar varias veces.
140 836 tramas se retuvieron al menos una vez. Los 170,25 s acumulados
de retención pueden solaparse con la recepción. No son tiempo recuperable.
El socket mon0 tenía 212 992 bytes de búfer de envío según ss. Siguiente
ensayo con el mismo archivo y posición, separando errno y midiendo la
espera al variar solo el búfer de ese socket. Vigilar si crece la latencia.

### Segunda recepción con SO_SNDBUF efectivo de 512 KiB

Las dos copias locales de 546 691 545 bytes coinciden por SHA-256. La segunda
tardó 157,952 s (3,46 MB/s), 17,24 s menos y un 10,9 % más de rendimiento.
Solo hay una medición por configuración. La diferencia puede incluir variación
de radio. El ajuste temporal de systemd en /run desaparece al reiniciar.

En las 1580 ventanas guardadas del segundo ensayo desde 37 400 hasta
195 400 ms hubo 242 783 inyecciones aceptadas y 407 833 intentos fallidos,
todos EAGAIN/EWOULDBLOCK. Se retuvieron 136 051 tramas. Sin descartes
AF_PACKET registrados ni truncamientos. El socket no admitía nuevos envíos
en esos instantes. Falta determinar qué limita el vaciado de la cola.
Siguiente prueba propuesta, variar únicamente la tasa solicitada para las
confirmaciones TCP y comprobar si el controlador respeta esa petición.

### Tercera recepción con 512 KiB y POLLOUT

546 691 545 bytes en 162,677 s (3,36 MB/s). Las tres copias coinciden
por SHA-256. Fueron 4,725 s más que en el segundo ensayo. Una repetición
por ajuste no permite atribuir la diferencia a POLLOUT.

Las 1647 ventanas registradas de esta sesión, incluida la negociación,
contienen cero despertares exclusivos por POLLOUT y 246 089 ACK sin datos.
Del tiempo de retención clasificado, 150,529 s siguieron a EAGAIN y 9,115 s
a una espera de AWDL. El 94,3 % corresponde al primer grupo. Esto mide
la causa previa a cada espera, no el tiempo de ocupación física de la radio.
No se justifica activar POLLOUT por defecto. Siguiente hipótesis, reducir
confirmaciones acumulativas redundantes cuando la cola ya está saturada.

### Medición de colas sin cambiar la configuración de la tercera prueba

Antes de repetir, awdl0 acumulaba 756 descartes TX y su qdisc fq_codel
registraba cero descartes. Se desconoce cuándo ocurrieron y qué tráfico
afectaron. mon0 y awdlibss0 usan noqueue. Ejecutar desde la raíz
`python3 -B tools/medir_colas.py` para muestrear cada segundo. Alinear
radio_ms con start_ms de la telemetría. Restar los contadores justo antes
y después del envío solo si el índice de cada interfaz se conserva. q_qlen,
q_backlog y socket_tx son valores instantáneos que pueden omitir picos.
socket_tx mide memoria de envío contabilizada por Linux. No representa
bytes de video. Si hay varios sockets mon0 se omite ese dato.

### Cuarta recepción con las mismas opciones y muestreo de colas

546 691 545 bytes en 170,575 s (3,21 MB/s). Las cuatro copias locales
coinciden por SHA-256. En el intervalo de radio 475500–647900 ms que
abarca la carga, awdl0 pasó de 756 a 2111 descartes TX. De los 1355
nuevos, 1204 se concentraron en un solo intervalo de aproximadamente
un segundo y solo cuatro intervalos registraron aumentos. Sin descartes
en las qdisc, en mon0, en awdlibss0 o en los contadores AF_PACKET leídos.

En 168 de 169 muestras con más de 500 000 bytes entrantes por intervalo,
la memoria de envío de mon0 alcanzó al menos el 90 % del límite efectivo
de 512 KiB. Hubo 457 449 intentos fallidos y cero avisos POLLOUT exclusivos
útiles. La presión sostenida en el socket coincide con descartes puntuales
en el TAP. No permite identificar los paquetes descartados ni atribuir
la velocidad a esos cuatro episodios. Investigar el drenaje en rtw88 USB.

### Quinta recepción y control entre teléfonos

Con 64 KiB y POLLOUT, 546 691 545 bytes en 160,787 s (3,40 MB/s).
Las cinco copias locales coinciden por SHA-256. Entre 40500 y 204700 ms
hubo 3269 descartes TX en awdl0 y 447006 intentos fallidos de retorno.
159 de 161 muestras activas alcanzaron el 90 % de memoria del socket.
La cola corta no ofrece una ventaja clara. El usuario cronometró 19 s
del iPhone 8 al 14 Pro Max, unos 28,8 MB/s si iOS envió el mismo tamaño.
Esto descarta un techo general de 3,4 MB/s del emisor en esas condiciones.
Se desconocen la negociación Wi-Fi y el tamaño exacto entre teléfonos.

### Ensayo de recepción agrupada

Conservar 64 KiB y POLLOUT para cambiar una sola variable respecto a la
quinta prueba. HYTSIDROP_TAP_GRO=1 solicita IFF_NAPI en awdl0 y configura
gro_flush_timeout en 250000 ns. El [controlador TAP](https://github.com/torvalds/linux/blob/master/drivers/net/tun.c)
usa napi_gro_receive en esa ruta. GRO habilitado en ethtool por sí solo
no garantiza agrupación. Medir ACK por MB y descartes además de velocidad.
El temporizador puede añadir latencia. Al recrear el TAP sin la variable
se recuperan las opciones normales.

### Sexta recepción con NAPI y GRO, 15 de diciembre de 2026

546 691 545 bytes en 82,401 s de carga, 6,635 MB/s aproximadamente.
Las seis copias locales coinciden por SHA-256. Respecto a la quinta prueba
con el mismo búfer de 64 KiB y POLLOUT, la velocidad aumentó un 95 %.
En las ventanas de radio 82400–167600 ms se observaron 93 006 ACK TCP
sin datos frente a 240 524 antes (61 % menos). El contador de descartes
TX de awdl0 no aumentó. La memoria de envío seguía al 90 % o más en
79 de 83 muestras activas. El resultado es compatible con una reducción
del tráfico de retorno. Falta repetir en archivos largos y en el iPhone 14.

El [perfil USB](../tools/usb-rtl8821cu.conf) se instaló localmente en
/etc/systemd/system/hytsidrop@usb.service.d/usb-rtl8821cu.conf. Se aplica
al modo USB, incluso si cambia el adaptador. No modifica el modo interno
ni inicia el servicio al arrancar. Para revertir, retirar ese archivo,
ejecutar systemctl daemon-reload y volver a abrir el receptor tras detenerlo.
