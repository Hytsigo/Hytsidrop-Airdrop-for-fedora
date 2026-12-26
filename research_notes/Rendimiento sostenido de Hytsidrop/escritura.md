# Rendimiento sostenido de Hytsidrop

## ¿Hay trabajo acumulativo (coste que crece con el prefijo recibido)?

### Takeaway
No. En la ruta de recepción de luftlift no hay trabajo que crezca con el prefijo ya recibido; los tamaños usan `u64`, el límite es 32 GiB y no existe relectura ni copia del archivo parcial a medida que crece.

### Cited Findings
- `stream.rs` `stage`: los contadores `total`, `size` y `left` son `u64`; el búfer de 256 KiB se reusa entre entradas y no hay relectura del prefijo; `read_exact`/`write_all` avanzan líneaalmente sobre el archivo — [Source](../../crates/luftlift-rs/src/stream.rs#L191-L247)
- `stream.rs` `stream.rs` comentarios del módulo: "Bounded-memory AirDrop uploads", límite 32 GiB, un upload a la vez — [Source](../../crates/luftlift-rs/src/stream.rs#L1-L12)
- `server.rs`: `MAX_UPLOAD_BYTES = 512 MiB`; `Blocks`/`Chunks` decodifican dvzip y chunked en streaming, un bloque/cabecera a la vez; el lector TLS usa `BufReader` de 64 KiB — [Source](../../crates/luftlift-rs/src/server.rs#L27-L38, #379-L389)
- `cpio.rs` `step_odc_entry`: inspecciona una cabecera sin copiar los bytes del payload; `read_odc_cpio` devuelve `data` como préstamo (`&'a [u8]`) del input — [Source](../../crates/luftlift-rs/src/cpio.rs#L135-L168, #73-L119)
- `dvzip.rs` `dvzip_to_cpio`: procesa bloques dvzip uno a uno con `take((MAX_UPLOAD_BYTES - out.len()) + 1)` y `extend_from_slice` incremental; no acumula trabajo por bloque previo — [Source](../../crates/luftlift-rs/src/dvzip.rs#L40-L73)
- `rx_metrics.rs`: historial circular de 1200 ventanas (100 µs cada una), serializado fuera del cerrojo; no recorre toda la transferencia por consulta — [Source](../../crates/filin-rs/src/rx_metrics.rs#L244-L334)
- `diagnostico-largo.md`: "no hay un trabajo que crezca con el prefijo ya recibido" y "no hay un escalón de pérdida de caudal al cruzar 2 ni 4 GiB" — [Source](../../docs/diagnostico-largo.md#L69)

### Inferences
- El coste por byte recibido es aproximadamente constante en la capa de aplicación; cualquier ralentización sostenida debe venir del enlace (radio/AWDL), el retorno TCP/ACK, el disco o el teléfono, no de una complejidad acumulativa del receptor.

### Gaps
- No hay medidas in situ de `Recv-Q`/`skmem`/`Dirty`/`Writeback` durante una transferencia ya terminada; la presión local de escritura/CPU queda como variable abierta — [Source](../../docs/diagnostico-largo.md#L53, #78)

## ¿Hay copias evitables en recepción TLS, dvzip/CPIO y escritura?

### Takeaway
Sí hay copias, pero la mayoría están justificadas por seguridad/atomicidad. Algunas ya están optimizadas (búfer reusado, préstamo de CPIO), y una ruta (no-streaming) acumula todo el cuerpo en RAM antes de escribir.

### Cited Findings
- TLS: rustls bufferiza las escrituras internamente; el `100 Continue` requiere `flush()` explícito para no quedar retenido en el capa de cifrado — [Source](../../crates/luftlift-rs/src/server.rs#L213-L216, #405-L410)
- `read_body` con `Content-Length`: `vec![0u8; len]` de una sola asignación, luego `read_exact` — una copia del socket al `Vec` del cuerpo — [Source](../../crates/luftlift-rs/src/server.rs#L259-L261)
- `handlers.rs` `decode_upload_body` (ruta no-streaming): `body.to_vec()` para CPIO, `dvzip_to_cpio(body)` para dvzip, y `read_odc_cpio` clona cada `entry.data` a `Vec<u8>` dentro de `ReceivedFile` — todo el cuerpo reside en RAM — [Source](../../crates/luftlift-rs/src/handlers.rs#L57-L68, #17-L18)
- `dvzip.rs` `dvzip_to_cpio`: cada bloque comprimido se descomprime con `ZlibDecoder::read_to_end` en un `Vec` nuevo antes de `extend_from_slice` al `out` — copia unavoidable de la descompresión, pero acotada por `MAX_UPLOAD_BYTES` — [Source](../../crates/luftlift-rs/src/dvzip.rs#L64-L70)
- `stream.rs` `stage`: búfer de 256 KiB reusado entre entradas; `read_exact` en el búfer y `write_all` al archivo temporal — una sola copia intermedia por bloque de 256 KiB — [Source](../../crates/luftlift-rs/src/stream.rs#L191-L245)
- `stream.rs` `commit`: `hard_link` del `.part` al nombre final + `sync_all` del directorio; no copia el contenido del archivo al publicar — [Source](../../crates/luftlift-rs/src/stream.rs#L257-L277)
- `server.rs` `save_received_file`: `write_all` + `sync_all` por entrada recibida — [Source](../../crates/luftlift-rs/src/server.rs#L608-L638)

### Inferences
- La ruta streaming (`HYTSIDROP_STREAM`) evita acumular el cuerpo en RAM y escribe directo a disco por bloques de 256 KiB; la ruta no-streaming (`handlers`) es la que más copia y memoria usa, pero solo se usa cuando streaming está desactivado.
- Las copias más caras son la descompresión dvzip (un `Vec` por bloque) y la escritura final a disco; ninguna es triviale de eliminar sin cambiar el formato de entrada o la semántica de atomicidad.

### Gaps
- No se cuantificó cuántas copias totales hace una transferencia típica ni cuánto representa cada una en el perfil de CPU del receptor.

## ¿Hay bloqueos evitables (presión de E/S)?

### Takeaway
Sí. Varios puntos bloquean en E/S o esperan sincrónicamente: `sync_all`/`sync_data` por archivo y directorio, `hard_link` con reintentos de nombre, lecturas bloqueantes del socket TLS, y el único slot de retorno de filin que deja de leer el TAP mientras está ocupado.

### Cited Findings
- `save_received_file`: `file.sync_all()` tras cada `write_all` — bloqueo en disco por entrada — [Source](../../crates/luftlift-rs/src/server.rs#L629-L631)
- `stream.rs` `stage`: `dest.sync_data()` tras cada entrada guardada — [Source](../../crates/luftlift-rs/src/stream.rs#L246)
- `stream.rs` `commit`: `File::open(dir)?.sync_all()` tras publicar todos los archivos; bucle de hasta 10 000 `hard_link` con `numbered_filename` ante colisión — [Source](../../crates/luftlift-rs/src/stream.rs#L257-L277)
- `server.rs`: lectura del cuerpo con `read_exact` sin `set_read_timeout` salvo en streaming, donde se pone un timeout de 90 s solo para `/Upload` — [Source](../../crates/luftlift-rs/src/server.rs#L260, #433)
- `server.rs` `notify_files_received` / `prompt_confirm_incoming`: spawn de `notify-send`/`xdg-open`/`zenity` con timeouts de 35-60 s en hilos aparte — [Source](../../crates/luftlift-rs/src/server.rs#L1037-L1059, #1145-L1181)
- `desktop_approval`: `UnixStream` con `read_timeout` de 62 s y `write_timeout` de 2 s — [Source](../../crates/luftlift-rs/src/server.rs#L953-L954)
- `RX-METRICS.md`: filin usa un único slot de retorno pendiente; con el slot ocupado deja de leer del TAP y reintenta al pasar por la puerta de envío; `POLLOUT` es optativo y no está activo por defecto — [Source](../../crates/filin-rs/RX-METRICS.md#L52, #66)

### Inferences
- Los `sync_all`/`sync_data` por entrada alargan el cierre de cada transferencia pero no explican por sí solos una deriva de minutos en un solo parcial; sí encarecen el cierre.
- El bloqueo más relevante para presión sostenida es el único slot de retorno de filin: cuando está ocupado, el receptor deja de leer tramas del TAP, lo que puede retroalimentar presión de llegada.

### Gaps
- No hay datos de cuánto tiempo pasa el socket en `sync_all` ni si el disco es el cuello en transferencias largas; la traza no descarta presión de escritura/CPU del PC.

## ¿Hay degradación progresiva (coste que crece con bytes o tiempo)?

### Takeaway
No se evidenció degradación progresiva del receptor. La caída medida (6,18 → 3,54 MB/s entre los extremos de un parcial de 6,3 GB) se atribuye a menor entrega de MPDU con carga, más huecos intermedios de 5–20 ms y la pausa AWDL estable (~1,05 s), no a un límite de tamaño ni a trabajo acumulativo en Hytsidrop.

### Cited Findings
- `diagnostico-largo.md`: "No hay evidencia de un límite de tamaño en el receptor ni de un cambio sostenido de PHY"; la caída "ya está en la llegada de datos al monitor y a TCP" — [Source](../../docs/diagnostico-largo.md#L3, #72)
- `diagnostico-largo.md` tabla de umbrales: ni 2 GiB ni 4 GiB se distinguen como discontinuidad sostenida sobre la variabilidad local — [Source](../../docs/diagnostico-largo.md#L17-L26)
- `server.rs`: `QuickAckStream` cambia al pasar el primer MiB del cuerpo (`UPLOAD_ACK_WARMUP = 1 MiB`), no a 2 GiB — coste por lectura, no contador de GiB — [Source](../../crates/luftlift-rs/src/server.rs#L37-L38, #429-L433)
- `stream.rs`: no hay relectura del prefijo ni rama a 2/4 GiB; `sync_data` por entrada y `hard_link`/`sync_all` solo al publicar — [Source](../../docs/diagnostico-largo.md#L69)
- `diagnostico-largo.md`: HT MCS 7 estable (98,30 % → 99,22 %) y Retry bajo (2,61 % → 3,35 %); no hay descenso sostenido de PHY ni aumento de Retry comparable a la caída de caudal — [Source](../../docs/diagnostico-largo.md#L53)
- `diagnostico-largo.md`: MPDU con carga/segundo cae de 4784 a 2582 entre extremos; payload/MPDU sube de 1300,5 B a 1377,2 B; huecos 5–20 ms pasan de 3185 a 13 741 — [Source](../../docs/diagnostico-largo.md#L32-L44)

### Inferences
- La caída de caudal es del lado del envío/enlace (disponibilidad AWDL, pacing del iPhone, temperatura/energía del teléfono, contienda con el AP) más que del receptor; el receptor apenas puede influirla salvo via ACK/retorno y búferes de socket.
- Quedan abiertas como causas: disponibilidad/pacing del iPhone (exportación de Fotos, temperatura, ahorro de energía), contienda o entrega USB/driver no visible en contadores, y backpressure local por CPU o escritura — [Source](../../docs/diagnostico-largo.md#L72)

### Gaps
- No se separó con certeza la causa térmica del teléfono de la de red/local; falta medir `Recv-Q`/`skmem`, CPU de filin/luftlift y presión de I/O durante una transferencia larga — [Source](../../docs/diagnostico-largo.md#L78)
