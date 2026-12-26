# Rendimiento del envío desde el PC

26 de diciembre de 2026 · Fedora 43 · Linux 7.3.4

La última [medición con el iPhone 14 estándar](rtw88-ba-tx.md) anterior a estos cambios fue de 32 MiB en 102,753 s, con HTTP 200 (0,327 MB/s). Con este ajuste TCP y el [perfil adaptativo de la USB](usb-rates.md) se midieron después 3,680 MB/s con HTTP 200. La prueba conjunta no aísla el efecto de TCP. La meta es alcanzar al menos 10 MB/s de datos útiles, calculados con el tamaño original dividido entre los segundos desde el inicio de la carga hasta la respuesta HTTP final satisfactoria, en millones de bytes por segundo.

## Cambio en el escritorio

[El emisor](../desktop/send.py) usa `TCP_NOTSENT_LOWAT` de 128 KiB después de que el destinatario acepta. Linux puede ajustar el búfer para cubrir el tiempo que tardan en volver los ACK. El umbral limita cuándo se vuelve a escribir en función de los datos todavía sin transmitir. No es un máximo absoluto de memoria ni de datos en vuelo. Si falla, se conserva el ajuste anterior de `SO_SNDBUF`. Las opciones son locales al socket de envío. La barra resta la cola TCP pendiente, que incluye sobrecarga TLS. La cifra es aproximada y el receptor confirma el éxito con HTTP 200.

## Banco local reproducible

Las pruebas crean espacios de nombres de red temporales y solo procesan bytes generados en memoria. Requieren Linux con espacios de nombres de usuario, TAP, veth, iproute2, netem, TBF, OpenSSL, Python con `os.setns` y `os.unshare`, y las dependencias Rust disponibles localmente. No requieren sudo.

```bash
python3 -IB tools/bench_upload_queue.py
bash tools/bench_filin_queue.sh
for n in 11 15 16; do
    HYT_SLOTS=$n bash tools/bench_filin_queue.sh --stack
    HYT_SLOTS=$n HYT_LONG=1 bash tools/bench_filin_queue.sh --stack
done
bash tools/bench_filin_queue.sh --slow
```

La primera prueba aísla TCP y TLS en loopback. La segunda comprueba la integridad y el orden de 65.536 tramas a través de AF_PACKET. El modo `--stack` une dos pilas TCP/IPv6 mediante TAP de MTU 1450, con 12 ms de demora añadida por sentido. El [relé de prueba](../crates/filin-rs/src/queue_bench.rs) reutiliza la clasificación de segmentos, la encapsulación AWDL, QoS TID 3, la compuerta de transmisión, la inyección con AF_PACKET y la decodificación de filin. El par veth transporta esas tramas con una cabecera Ethernet exterior. TBF limita la salida virtual a 120 Mbit/s. El receptor TLS calcula SHA-256 del flujo íntegro antes de devolver la confirmación local.

La prueba sustituye la presencia del par por un reloj de 16 ranuras de 65,536 ms. Con 11 activas se simulan dos ausencias de 3 y 2 ranuras según la [secuencia candidata observada](awdl-asociacion.md). Con 15 se simula una ausencia de una ranura. No se reproducen el firmware, la negociación BA, los reintentos de la radio, el medio compartido, la aceptación en iOS, DVZip ni HTTP. La confirmación del banco es propia de la prueba. No hubo un envío AirDrop.

[Registro de las 25 pasadas integradas](../reports/envio-local-2026-12-26.json). La clave `wide` indica el uso de la variante de 192 KiB y `full_seconds_MB` recoge los segundos completos en las pruebas largas y lentas.

### Resultados de 32 MiB

Medias de dos pasadas por configuración, en MB/s decimales, en orden A, B, C, C, B, A. A usa el límite fijo de TCP y 64 KiB de búfer efectivo AF_PACKET. B cambia solo TCP. C también amplía temporalmente el búfer AF_PACKET a 192 KiB.

| Ranuras disponibles | A · anterior | B · TCP ajustable | C · TCP y búfer BA |
|---|---:|---:|---:|
| 11 de 16 | 4,845 | 8,906 | 9,040 |
| 15 de 16 | 6,712 | 12,062 | 12,075 |
| 16 de 16 | 7,135 | 12,981 | 12,957 |

En estas condiciones el beneficio principal corresponde al ajuste TCP. El búfer de 192 KiB queda optativo por el poco cambio adicional y el riesgo de encolar demasiado durante una ausencia del teléfono. El modo lento usa 3 Mbit/s, 100 ms por sentido, ventana de recepción limitada a 420.480 bytes y 2 MiB por pasada. Tanto A como B dieron 0,314 MB/s en las dos pasadas. Una capacidad baja impuesta por el enlace sigue limitando el caudal.

### Comprobación de 128 MiB

Una pasada por escenario con B y `TCP_WINDOW_CLAMP` de 420.480 bytes en el receptor virtual. La media incluye el arranque de los datos y la confirmación. El intervalo muestra el mínimo y máximo de los segundos completos recibidos y excluye el último segundo parcial.

| Ranuras disponibles | Media MB/s | Intervalo MB/s |
|---|---:|---:|
| 11 de 16 | 9,191 | 7,700–9,814 |
| 15 de 16 | 12,580 | 11,207–12,730 |
| 16 de 16 | 13,441 | 12,157–13,615 |

## Variantes de hardware pendientes

[El ensayo reversible](../tools/ensayo_ba.sh) mantiene desactivadas las opciones adicionales por defecto. Estos comandos solo validan la preparación local.

```bash
base=(--rtw88-probe --ht40-mcs7)
bash tools/ensayo_ba.sh check "${base[@]}" --usb-control
bash tools/ensayo_ba.sh check "${base[@]}" --usb-release
bash tools/ensayo_ba.sh check "${base[@]}" --usb-release --sgi-control
bash tools/ensayo_ba.sh check "${base[@]}" --usb-release --sgi40
bash tools/ensayo_ba.sh check "${base[@]}" --usb-release --ba-window
```

- [Retirada de paquetes al completar USB](rtw88-usb-release.md). Comparar primero `--usb-control` y `--usb-release` con los mismos módulos. Se activan los diagnósticos de informes TX en ambos. Confirmar cuántos paquetes siguen ocupando memoria del socket con `usb_sock_owned` y contrastar las esperas y el caudal. La liberación prescinde de parte de la información por trama. Un USB completado no prueba recepción en el teléfono.
- [Guarda corta](rtw88-sgi40.md). Comparar `--sgi-control` y `--sgi40` con la misma opción USB en ambos. La variante exige compatibilidad actual del par y la radio. El controlador sigue pudiendo bajar la tasa. El máximo de 150 Mbit/s brutos de este modo no basta para 20 MB/s de datos útiles.
- `--ba-window` prueba una ampliación del búfer de monitor compartido en la primera trama de carga QoS del par registrado. Se vuelve al valor anterior al perder la vinculación o en la primera revisión tras 250 ms sin carga. Las revisiones se hacen aproximadamente cada 100 ms. Usarlo como única diferencia entre dos pruebas.
- [El comparador](../tools/comparar_ba.py) resume los contadores de las variantes bajo `retiro_usb`. La diferencia `sin_callback` se interpreta después de drenar las colas. Las dos instantáneas no son atómicas. Los registros anteriores que carecen de la instrumentación omiten ese campo.

Al evaluar en hardware se necesita una muestra autorizada con confirmación final. Mantener posición y teléfono y alternar el orden de los modos. La [observación independiente](observar-awdl-wlo1.md) puede aportar evidencia de tasa y reintentos. Si no hay metadatos de agregación suficientes, el tamaño del agregado queda desconocido.
