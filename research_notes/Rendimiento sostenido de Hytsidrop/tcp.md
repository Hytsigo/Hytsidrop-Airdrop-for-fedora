# TCP, ACK, NAPI/GRO y ventanas en recepción (Hytsidrop)

## ¿Qué hace hoy el código y qué dicen los docs locales frente a Linux?

### Takeaway
Hytsidrop ya ataca tres puntos relevantes del lado receptor: reduce ACK diferidos con `TCP_QUICKACK` (por defecto, rearme tras cada lectura; modo automático solo para cuerpo de `/Upload` tras 1 MiB), aumenta `SO_RCVBUF` a 2 MiB al aceptar sockets, y puede activar NAPI/GRO en el TAP `awdl0` (`IFF_NAPI` + `gro_flush_timeout=250000`). Las docs locales muestran que NAPI/GRO mejoró la prueba corta (240524→93006 ACK sin datos) pero GRO 500 µs y `SO_SNDBUF` 512 KiB no dieron ventaja reproducible; se guardó 250 µs/64 KiB. No hay uso de `TCP_INFO`/`getsockopt` en código.

### Cited Findings
- El servidor acepta TCP y configura `TCP_NODELAY` y, en Linux, `SO_RCVBUF=2*1024*1024` en el socket aceptado. — [crates/luftlift-rs/src/server.rs:143-166](../../crates/luftlift-rs/src/server.rs#L143)
- `QuickAckStream` rearma `TCP_QUICKACK` al crear el stream y después de lecturas exitosas (`read()`), con contador de prueba. — [crates/luftlift-rs/src/server.rs:52-111](../../crates/luftlift-rs/src/server.rs#L52)
- El modo experimental `HYTSIDROP_UPLOAD_ACK_AUTO=1` aplica solo a `POST /Upload`: mantiene QUICKACK durante TLS/cabeceras/handshake/`100 Continue` y el primer MiB del cuerpo (bytes TCP entregados a TLS), luego deja de rearmar; al terminar/fallar lectura rearma QUICKACK. No pone `TCP_QUICKACK=0` ni filtra ACK. — [crates/luftlift-rs/src/server.rs:35-136](../../crates/luftlift-rs/src/server.rs#L35), [crates/luftlift-rs/UPLOAD-ACK-AUTO.md:1-52](../../crates/luftlift-rs/UPLOAD-ACK-AUTO.md#L1)
- La lectura HTTP/TLS usa `BufReader` de 64 KiB sobre `rustls::StreamOwned<ServerConnection, QuickAckStream>`; el cuerpo se lee con `read_exact` (Content-Length), chunked con parsing propio, o streaming de upload. Hay drenaje final de conexión con timeout. — [crates/luftlift-rs/src/server.rs:16,112,253-390,453-468](../../crates/luftlift-rs/src/server.rs#L16)
- `server` no usa `TCP_INFO`, `getsockopt` de métricas TCP, ni ajusta ventana TCP del lado app más allá de `SO_RCVBUF`; tampoco toca `SO_SNDBUF` del socket TCP (el ajuste de SNDBUF en filin es de AF_PACKET monitor). — búsqueda local `rg TCP_INFO|getsockopt.*TCP_INFO` sin resultados; [crates/luftlift-rs/src/server.rs](../../crates/luftlift-rs/src/server.rs#L143)
- Filin abre TAP `awdl0` como `IFF_TAP|IFF_NO_PI|O_NONBLOCK`; con `HYTSIDROP_TAP_GRO=1` añade `IFF_NAPI` y escribe `/sys/class/net/awdl0/gro_flush_timeout` = `250000` ns. — [crates/filin-rs/src/lib.rs:8967-9002](../../crates/filin-rs/src/lib.rs#L8967)
- Linux `tcp(7)`: `TCP_QUICKACK` habilita ACK inmediatos pero **no es permanente**; operaciones posteriores del protocolo pueden volver a entrar/salir de quickack según procesamiento interno/timeouts de delayed ACK/transferencia. — [tcp(7) man7.org](https://man7.org/linux/man-pages/man7/tcp.7.html)
- Linux kernel `tun.c` (master): en modo NAPI, paquetes escritos al TAP esperan en `sk_write_queue` y se entregan por `tun_napi_poll()` → `tun_napi_receive()` → `napi_gro_receive()`. La cola NAPI está acotada (`tun_napi_queue_full` contra `net_hotdata.max_backlog`); si está llena, se descarta y se programa NAPI. — [linux/drivers/net/tun.c](https://github.com/torvalds/linux/blob/master/drivers/net/tun.c)
- Documentación NAPI Linux: `gro_flush_timeout` se reutiliza para controlar el retraso del timer de repoll/software IRQ coalescing; `napi_defer_hard_irqs` controla polls vacíos antes de volver a IRQs HW. — [kernel docs NAPI](https://www.kernel.org/doc/html/latest/networking/napi.html)

### Inferences
- La estrategia local de QUICKACK está alineada con la semántica Linux: como el flag no es permanente, rearmarlo tras lecturas tiene sentido en AWDL con ventanas de canal cortas; pero también implica que “ACK automático” no equivale a ACK diferido clásico siempre, sino a dejar que la heurística TCP retome control.
- El beneficio observado de NAPI/GRO encaja con la ruta kernel (`napi_gro_receive`) porque agrupa segmentos antes de subirlos a la pila IP/TCP, reduciendo overhead por paquete y potencialmente ACK por MB; pero depende de temporizador (`gro_flush_timeout`) y de que haya tráfico suficiente/coalescible.
- El cuello no está en lectura app obvia tipo “1 byte”: hay `BufReader` 64 KiB y lecturas de cuerpo grandes; el límite medido parece más de radio/retorno/ventanas AWDL que de copia usuario-kernel.

### Gaps
- No se verificó en esta sesión la versión exacta del kernel/runtime donde corrieron las pruebas (solo hay referencias de entorno en docs, p. ej. Fedora 7.3.4). La ruta real de `tun.c`/TCP puede diferir.
- No hay medición directa de ACK en el aire ni de estado TCP interno (`TCP_INFO`) para correlacionar delayed ACK/ventana/cwnd con las pausas.

## ¿Qué falta por aplicar o medir (TCP, lecturas, ventanas, ACK)?

### Takeaway
Falta instrumentación de estado TCP real del socket de recepción y una prueba A/B controlada del modo ACK automático con métricas de TCP+radio alineadas. También falta confirmar si la presión está en ventana/retransmisión TCP del iPhone, en retorno AWDL, o en emisión local de ACK.

### Cited Findings
- Plan local propone: ajustar GRO en caliente, reevaluar búfer con GRO activo, y solo si persiste presión de retorno probar modo TCP automático durante cuerpo de `/Upload`; medir ACK/MB, pausas, velocidad, bytes guardados/tiempo. — [docs/plan-10-mbs.md:21-39](../../docs/plan-10-mbs.md#L21)
- El doc de ACK automático pide comparar ACK/MB, caudal sostenido, pausa máxima y tiempo acumulado en pausas; verificar confirmación final iPhone y SHA-256 cuando aplique. — [crates/luftlift-rs/UPLOAD-ACK-AUTO.md:41-52](../../crates/luftlift-rs/UPLOAD-ACK-AUTO.md#L41)
- `medir_tcp.py` (según README/plan) muestrea `ss`/contadores TCP y parcial de archivo; RX-METRICS expone ventanas 100 ms con bytes TCP observados, huecos RX, retry, retorno, `EAGAIN`, retenciones AWDL, etc. — [README.md](../../README.md#L74), [crates/filin-rs/RX-METRICS.md:1-120](../../crates/filin-rs/RX-METRICS.md#L1)
- RX-METRICS ya advierte límites: `rx_tcp_payload_bytes` incluye TLS/retransmisiones y no equivale a bytes guardados; `EAGAIN`/aceptación AF_PACKET no confirma transmisión por radio; tiempos son de espacio de usuario. — [crates/filin-rs/RX-METRICS.md:11-19,52-73](../../crates/filin-rs/RX-METRICS.md#L11)
- Diagnóstico largo recomienda muestrear `Recv-Q`/`skmem` (`ss -tinm` del puerto 8771), CPU filin/luftlift, `Dirty/Writeback`, presión de I/O. — [docs/diagnostico-largo.md:78](../../docs/diagnostico-largo.md#L78)
- Serie tarde: control 250 µs 141.3 s/3.87 MB/s; 500 µs dio 137.1 s y 146.1 s (sin mejora clara). ACK automático 133.2 s/4.10 MB/s vs control 131.6 s/4.16 MB/s, con más ACK sin carga en ventana medida; no justifica mantener cambio. 512 KiB con GRO 250 µs: 141.4 s/3.87 MB/s. — [docs/plan-10-mbs.md:37-76](../../docs/plan-10-mbs.md#L37)

### Inferences
- Lo más útil siguiente es una matriz A/B pequeña y repetida (QUICKACK siempre vs auto), con misma ruta/radio/archivo, recogiendo simultáneamente: `rx-metrics` (huecos, retries, return_hold), `ss -tinm`/`TCP_INFO` del socket 8771, y bytes parciales. Sin eso no se puede atribuir pausa a ACK diferido, ventana TCP o disponibilidad AWDL.
- Como GRO 500 µs/512 KiB no ayudó, medir más granularidad (RTT/bytes_acked/retrans/rcv_wnd/snd_wnd del peer observado localmente) tiene más valor que seguir tocando esos dos knobs.

### Gaps
- No hay implementación de muestreo `TCP_INFO` en Hytsidrop/medidores (solo propuesta en tarea).
- No hay datos A/B repetidos suficientes del modo ACK automático con la telemetría completa actual para concluir efecto en pausas >65 ms.

## ¿Qué limitaciones tiene interpretar `TCP_INFO` al recibir?

### Takeaway
`TCP_INFO` es útil para diagnosticar el socket local, pero en este caso (receptor) no da visión directa del emisor iPhone ni de la red AWDL; además es ABI/versionada, snapshot y muchas métricas son del lado emisor/RTT/entrega local del stack, no “verdad en el aire”.

### Cited Findings
- Estructura Linux `tcp_info` expone campos como `tcpi_rtt/rttvar`, `tcpi_ato`, `tcpi_rcv_rtt`, `tcpi_rcv_space`, `tcpi_rcv_mss`, `tcpi_bytes_received`, `tcpi_bytes_acked`, `tcpi_bytes_sent`, `tcpi_total_retrans/retrans`, `tcpi_snd_cwnd`, `tcpi_snd_wnd`, `tcpi_rcv_wnd`, `tcpi_delivery_rate*`, `tcpi_busy_time/rwnd_limited/sndbuf_limited`, `tcpi_rcv_ooopack`; `tcpi_last_ack_sent` está marcado “Not remembered, sorry”. — [linux/uapi/linux/tcp.h](https://github.com/torvalds/linux/blob/master/include/uapi/linux/tcp.h)
- La definición/comments de Linux indican extensión por agregado de campos al final; el tamaño devuelto por `getsockopt(TCP_INFO)` indica qué campos llenó el kernel. — [linux/uapi/linux/tcp.h](https://github.com/torvalds/linux/blob/master/include/uapi/linux/tcp.h), [LLVM libc struct_tcp_info.h comment](https://github.com/llvm/llvm-project/blob/main/libc/include/llvm-libc-types/linux/struct_tcp_info.h)
- Guía práctica: tratar `TCP_INFO` como ABI versionada (chequear longitud/offset antes de leer), muestrear misma vida de socket, registrar unidades/tiempo; campos ausentes no son cero, y contadores requieren deltas en la misma conexión. — [Daniel Cosenza, “Linux TCP_INFO...”](https://danielcosenza.com/posts/lx-tcp-info-per-socket-telemetry-abi)
- `getsockopt(2)` define semántica value-result de `optlen` (el kernel puede devolver menos datos). — [getsockopt(2)](https://man7.org/linux/man-pages/man2/getsockopt.2.html)
- `tcp(7)` documenta `TCP_INFO` como opción TCP Linux y también advierte que QUICKACK no es permanente; no provee mapeo directo a “ACK salió en este ms”. — [tcp(7)](https://man7.org/linux/man-pages/man7/tcp.7.html)

### Inferences
- Para recepción (`/Upload` entrante), `bytes_received/data_segs_in/rcv_ooopack/rcv_wnd/rcv_space` pueden ayudar a ver presión local/ventana de recepción, pero no prueban la ventana de congestión real del iPhone ni si un ACK puntual llegó por AWDL.
- `tcpi_ato`/RTT pueden orientar sobre temporización/ACK delay observada por stack local, pero no equivalen a “cuántos ACK se emitieron” ni a “ACK diferido causó esta pausa”: hay que correlacionarlos con `rx_gaps`, retención de retorno AWDL y timestamps.
- `delivery_rate/busy_time/rwnd_limited/sndbuf_limited` están más orientados a transmisión/entrega; en receptor puro pueden ser poco informativos o malinterpretados si se leen como throughput de descarga.
- Si se implementa, debe hacerse con struct robusta por tamaño (`optlen`), muestreo periódico por conexión (`ss -tinm` o `getsockopt` propio), y nunca exponer datos personales; solo agregados.

### Gaps
- No se revisó implementación interna de kernel para cada campo `tcpi_*` en esta versión (solo UAPI/comentarios). La semántica fina de algunos campos puede variar por versión.
- No se sabe si la sesión AWDL/teléfono produce muestras estables de `rcv_rtt`/`delivery_rate` útiles en este flujo (necesita prueba local controlada).

## Recomendación de medición mínima (sin cambiar comportamiento por defecto)

### Takeaway
Medir antes de tocar más knobs: una captura A/B con QUICKACK habitual vs `HYTSIDROP_UPLOAD_ACK_AUTO=1`, mismo archivo/posición/canal, registrando TCP_INFO/ss y rx-metrics por ventana.

### Cited Findings
- Configuración guardada recomendada localmente: NAPI, GRO 250 µs, `SO_SNDBUF` efectivo 64 KiB, POLLOUT. — [docs/plan-10-mbs.md:8](../../docs/plan-10-mbs.md#L8)
- Mantener `upload_ack_auto` desactivado por defecto; activarlo solo por env var de ensayo. — [crates/luftlift-rs/src/server.rs:112-114,329](../../crates/luftlift-rs/src/server.rs#L112), [UPLOAD-ACK-AUTO.md](../../crates/luftlift-rs/UPLOAD-ACK-AUTO.md#L3)

### Inferences
- Propuesta concreta (lectura, no invasiva): durante `/Upload` muestrear cada 1 s `ss -tinHmo dst :8771`/`ss -tinm` y volcar `TCP_INFO` seleccionado (rtt/ato/rcv_rtt/rcv_space/bytes_received/rcv_ooopack/snd_wnd/rcv_wnd/total_retrans) junto con `start_ms` de `/rx-metrics`; marcar activación de `upload_ack_auto` y `upload_warmup_left` lógico por fase.
- Criterio de éxito: menos pausa acumulada >65 ms y/o más MB/s sin aumentar retransmisiones TCP, fallos de cierre ni huecos RX.

### Gaps
- No ejecutar aquí: requiere transferencia real y permisos/herramientas de sesión (y el usuario pidió sin sudo/tráfico/datos personales).

## Fuentes externas (Linux/docs primarias)
- tcp(7): https://man7.org/linux/man-pages/man7/tcp.7.html
- getsockopt(2): https://man7.org/linux/man-pages/man2/getsockopt.2.html
- Linux tcp_info UAPI: https://github.com/torvalds/linux/blob/master/include/uapi/linux/tcp.h
- Linux tun.c: https://github.com/torvalds/linux/blob/master/drivers/net/tun.c
- Linux NAPI docs: https://www.kernel.org/doc/html/latest/networking/napi.html
- Linux GRO API header: https://github.com/torvalds/linux/blob/master/include/net/gro.h
- Interpretación TCP_INFO (ABI/longitud): https://danielcosenza.com/posts/lx-tcp-info-per-socket-telemetry-abi
- Contexto delayed ACK/QUICKACK (secundario): https://en.wikipedia.org/wiki/TCP_delayed_acknowledgment
