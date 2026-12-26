# Hytsidrop · Plan para alcanzar 10 MB/s sostenidos

15 de diciembre de 2026. Solo planificación. No aplicar cambios durante una recepción.

## Punto de partida

- Flujo nativo Fotos → Compartir → AirDrop → Hytsidrop, aceptación manual, sin abrir la ventana. Mantener Wofi, notificaciones, inicio manual, destino y compatibilidad de ambos iPhone. USB RTL8821CU con rtw88, canal 149 HT40+, Block Ack y BSSID auxiliar. Reservar wlo1 para internet.
- [Perfil local de referencia](../tools/usb-rtl8821cu.conf) en /etc/systemd/system/hytsidrop@usb.service.d/usb-rtl8821cu.conf. NAPI, GRO a 250 µs, SO_SNDBUF efectivo de 64 KiB y POLLOUT. Conservar el binario y perfil funcionales antes de experimentar. [Historial de seis pruebas](velocidad-airdrop.md). Con el mismo video de 546 691 545 bytes se logró 82,401 s y 6,63 MB/s. Las seis copias tienen el mismo SHA-256. Al activar NAPI/GRO, los ACK sin datos bajaron de 240 524 a 93 006. Es una comparación individual.
- Transferencia larga verificada el 15 de diciembre. El tamaño anunciado, el guardado y el archivo local coinciden en 6 336 258 947 bytes. La carga tardó 1610,872 s, media de 3,93 MB/s. En 1200 ventanas de 100 ms se observaron 791 734 658 bytes TCP, 603 496 tramas con carga y 131 924 ACK sin datos. Incluye TLS y posibles retransmisiones. Faltan muestras del resto del envío. En la nueva serie, HYTSIDROP_MEASURE_DIR habilita el registro de partial_bytes por segundo en medir_colas.py para una sola recepción. Comparar deltas por minuto con monotonic_ms. Omitir muestras ausentes o ambiguas y separar las transferencias.
- El usuario midió 19 s entre los teléfonos. Se desconoce el tamaño exacto recibido y la negociación de radio. El iPhone 8 tiene margen. Para 10 MB/s hacen falta 80 Mb/s útiles, un 51 % más que la sexta prueba. 6 GB decimales tardarían 10 minutos y 15 GB, 25 minutos. El objetivo original de 15 GB en menos de 15 minutos exige superar 16,67 MB/s.

## Cómo decidir

Medir bytes guardados / elapsed_ms / 1000 en MB/s decimales, desde /Upload hasta guardado. Registrar aparte la espera en Fotos y la aceptación. Objetivo en el archivo de referencia, 54,67 s o menos. Confirmar en un video largo con al menos 10 MB/s de media. Un pico aislado no cuenta. Validar por separado el iPhone 14 estándar (actual), el iPhone 8 y, cuando esté disponible, el iPhone 14 Pro Max.

Mantener archivo, teléfono, posición, puerto USB, canal y red del teléfono constantes. Una sola transferencia a la vez. Verificar espacio previo. Para ahorrar tiempo usar el archivo corto, con una pasada de control por sesión. Cribar un cambio a la vez y repetir solo candidatos que mejoren al menos 5 %. Alternar A/B y B/A hasta reunir tres mediciones por condición finalista. Comparar medianas y rango. Si se solapan ampliamente, repetir antes de declarar mejora. Guardar SHA-256 de cada copia y comprobar igualdad para exportaciones idénticas. Si iOS recodifica, comprobar además tamaño anunciado, duración y reproducción. No borrar archivos del usuario.

Antes de cada serie reactivar los medidores temporales, detenidos después de la sexta prueba. [TCP](../tools/medir_tcp.py), [colas](../tools/medir_colas.py) y [radio](../crates/filin-rs/RX-METRICS.md). Leer /rx-metrics cada 15 s con cursor, pues solo conserva unos dos minutos. Separar sesiones al recrear awdl0. Registrar por MB los ACK, EAGAIN, descartes, segmentos fuera de orden y bit Retry. Incluir pausas máximas, caudal por segundo, CPU y tiempos de retención por causa. EAGAIN cuenta intentos repetibles. La ocupación del socket no equivale a tiempo de aire.

## Orden de ensayos

1. **Verificar el ancho sin cambiar la red.** Añadir en una futura versión contadores conjuntos de ancho, señal presente/ausente, MCS, intervalo de guarda y Retry por trama. En la muestra larga hubo 574 216 tramas etiquetadas 20 MHz, otras tantas sin señal y 29 280 a 40 MHz. Los histogramas marginales no prueban que sean las mismas tramas. rtw88 lee ancho del descriptor y puede actualizarlo con información PHY. Contrastar con una segunda radio pasiva si está disponible, sin desconectar wlo1. Si el enlace realmente opera solo a HT20, un flujo MCS 7 con guarda larga tiene 65 Mb/s brutos y el objetivo resulta imposible en ese modo. Con HT40 son 135 Mb/s brutos y hay margen teórico.
2. **Ajustar GRO en caliente entre envíos.** Primera prueba propuesta, cambiar únicamente gro_flush_timeout de awdl0 de 250000 a 500000 ns. Verificar lectura efectiva. Si reduce ACK/MB sin más pausas probar 1000000 ns. Si empeora, probar 125000 ns. Volver a 250000 ns al terminar. No tocar otras interfaces. El valor influye en el temporizador NAPI y no garantiza una espera exacta para cada segmento. Si los ACK bajan pero el caudal se estanca, dejar de ampliar el intervalo.
3. **Reevaluar el búfer con GRO activo.** Con el mejor intervalo, comparar 64 KiB con el predeterminado real del sistema (antes 208 KiB) y solo si conviene con 512 KiB. Las pruebas anteriores de 208 y 512 KiB carecían de NAPI. Verificar mediante ss. Mantener POLLOUT constante y comprobar aparte si se puede retirar, dado que no hubo despertares exclusivos útiles en las pruebas previas.
4. **Ajustar TCP solo si persiste presión del retorno.** En [server.rs](../crates/luftlift-rs/src/server.rs) se rearma TCP_QUICKACK tras cada lectura. Preparar un modo optativo que mantenga el comportamiento en descubrimiento, aceptación, inicio y final, dejando a Linux decidir durante el cuerpo de /Upload. Comparar ACK/MB, pausas y velocidad. Si el teléfono abandona el canal antes de la confirmación o hay regresiones, revertir. No eliminar ACK manualmente.
5. **Si hay techo de radio.** Comparar 149 y 44 solo si son legales localmente y ambos admiten recepción y descubrimiento con el ancho necesario. Observar MCS, ventanas de disponibilidad AWDL y reintentos. Valorar reordenamiento limitado solo con desorden medido. No anunciar VHT80 sin recepción real compatible. Si el USB sigue limitado, probar prestado un adaptador con VHT80 y soporte Linux demostrado para recepción AWDL. El resultado publicado para MT7921 PCIe parcheado no se extrapola a USB. No comprar aún.
6. **Validación final.** Repetir con el mismo video desde el 14 estándar, después con el de 6 GB en el perfil ganador. Comprobar también PC → iPhone, descubrimiento, aceptación, rechazo, cierre de ventana y parada manual. Asegurar que el perfil anterior sigue disponible. Solo persistir mejoras reproducibles. Detener ensayos ante desconexión, corrupción, pérdida de descubrimiento o pausas repetidas. Revertir al perfil inicial una vez que no haya transferencias activas.

## Fuentes y límites

- [Linux NAPI](https://docs.kernel.org/networking/napi.html) y [ruta TAP](https://github.com/torvalds/linux/blob/master/drivers/net/tun.c), funciones tun_napi_receive y tun_napi_poll. La ruta IFF_NAPI llama a napi_gro_receive.
- [tcp(7)](https://man7.org/linux/man-pages/man7/tcp.7.html), el efecto de TCP_QUICKACK es temporal. La política cambia según el estado de TCP.
- [rtw88 RX](https://github.com/torvalds/linux/blob/master/drivers/net/wireless/realtek/rtw88/rx.c) y [RTL8821C](https://github.com/torvalds/linux/blob/master/drivers/net/wireless/realtek/rtw88/rtw8821c.c), revisar RTW_RX_DESC_W4_BW y query_phy_status_page1. Rama pública master, verificar contra Fedora antes de modificar el controlador.
- [Owly #62](https://github.com/t4t5/owly/pull/62), [#59](https://github.com/t4t5/owly/pull/59) y [diagnóstico local de retorno](rtw88-retorno.md). Resultados externos con otros equipos, útiles para diseñar ensayos.

## Serie de la tarde, 15 de diciembre

Control a 250 µs, mismo SHA-256 que las seis copias previas. 546 691 545
bytes en 141,312 s (3,87 MB/s). NAPI activo, 64 KiB efectivos y POLLOUT.
Los primeros cuatro bloques de 30 intervalos de escritura rindieron 4,00,
3,79, 3,86 y 3,84 MB/s. No hubo descartes TX en awdl0 entre la primera
y la última muestra parcial. El resultado de 6,63 MB/s no se reprodujo.
Usar este nuevo control para comparar los 500 µs y volver a medir 250 µs
con la misma versión de la telemetría para aislar efectos del reinicio.

A 500 µs hubo dos recepciones de 137,123 y 146,110 s (3,99 y 3,74 MB/s).
Las tres copias de la tarde coinciden por SHA-256. De 901 205 tramas con
carga en los dos registros, 803 027 figuran a 20 MHz sin señal y 98 178
a 40 MHz con señal. No se puede concluir que el enlace sea HT20.
Se restauraron 250 µs. El medidor de colas registra las secuencias de canal
de pares vistos en el último segundo sin direcciones. Con varios pares
no se puede atribuir una secuencia al emisor sin evidencia adicional.

### Política TCP automática con el iPhone conectado

El 15 de diciembre a las 16:54, 546 691 545 bytes en 133,198 s (4,10 MB/s).
SHA-256 igual al control anterior de 131,567 s (4,16 MB/s). GRO a 250 µs
y búfer efectivo de 64 KiB. Con margen de 1,1 s alrededor de las muestras
parciales se contaron 107 417 ACK sin carga frente a 99 558 en el control.
La suma de máximos de huecos entre 65 y 250 ms fue 43,60 s frente a 41,91 s.
En 131 de 131 muestras hubo una secuencia de 11 ranuras en 149. Sin nuevos
descartes TX de awdl0 durante el parcial. Una pasada no demuestra regresión,
pero no justifica mantener el cambio. Próximo ensayo con QUICKACK habitual,
GRO a 250 µs y 512 KiB en el socket de envío.

### Búfer de 512 KiB con GRO activo

17:01, 546 691 545 bytes en 141,360 s (3,87 MB/s). SHA-256 igual al control.
En 139 de 139 muestras parciales hubo una secuencia de 11 ranuras en 149.
Cero descartes TX nuevos en awdl0. Suma de máximos de huecos de 65 a 250 ms
de 45,94 s, con el mismo margen de 1,1 s. Las dos referencias de 64 KiB con
GRO a 250 µs y el teléfono asociado dieron 3,80 y 4,16 MB/s. El resultado
queda dentro de esa variación. No hay evidencia para persistir 512 KiB.
No se observó 44 en las secuencias de los últimos 250 muestreos. Priorizar
el contraste con el iPhone 14 estándar antes de cambiar el canal fijo.
