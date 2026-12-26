# Validación técnica independiente de Hytsidrop a 10 MB/s

## ¿Qué validan las pruebas offline y el benchmark de recepción?

### Takeaway
La suite Rust pasa completa offline. La prueba acotada ejecutó el extractor y guardado streaming reales sobre 600 MiB sintéticos dos veces y dio aproximadamente 1,36 GiB/s (1,46 GB/s decimales) de tiempo interno; esto descarta un cuello de botella obvio del bucle de extracción en esta máquina, pero no demuestra 10 MB/s sostenidos durante una transferencia real porque no incluye TLS, TCP, radio ni una medición sostenida de persistencia física.

### Cited Findings
- `cargo test --workspace --offline --quiet`: filin-rs, 261 pasaron; luftlift-rs, 162 pasaron y 3 quedaron ignoradas; binarios principales, 3 pasaron; sin fallos. [Suite del workspace](../../Cargo.toml)
- Benchmark reproducible ejecutado: `mkdir -p /tmp/opencode && TMPDIR=/tmp/opencode /usr/bin/time -f 'elapsed_s=%e user_s=%U system_s=%S max_rss_kb=%M' cargo test -p luftlift-rs --offline stream::tests::large_upload -- --ignored --exact --nocapture`. Pasada 1: prueba 0,43 s, comando 0,52 s, 47 976 KiB RSS máximo. Pasada 2: prueba 0,43 s, comando 0,49 s, 48 464 KiB RSS máximo. Ambas pasaron.
- La prueba `large_upload` produce una entrada CPIO sintética con un cuerpo `io::repeat(42)`, pasa por `receive` → `stage` → `commit`, escribe el archivo, llama `sync_data`, publica y elimina el temporal. El flujo usa `Content-Length` y `application/x-cpio`; no lee medios del usuario. [Implementación y prueba](../../crates/luftlift-rs/src/stream.rs)
- A 600 MiB / 0,43 s, el caudal derivado del tiempo interno de prueba es ~1 395 MiB/s (~1 463 MB/s decimales). Esta cifra mide un pase breve en el entorno actual, no rendimiento sostenido de almacenamiento ni una recepción de red. La prueba no imprime bytes/s por sí sola; la división se hizo a partir del tamaño y la duración reportados.
- La ruta productiva streaming de `/Upload` llama a `stream::stage` y luego `commit`, y registra tiempo total desde antes de procesar el cuerpo. Este benchmark cubre el núcleo de archivo de esa ruta, pero no el handler TLS/HTTP que lo invoca. [Ruta `/Upload`](../../crates/luftlift-rs/src/server.rs#L379)
- La ruta reutiliza un buffer de extracción de 256 KiB, conserva los bloques dvzip en un buffer con máximo de 16 MiB, usa tamaños de archivo `u64` y limita la carga descomprimida a 32 GiB. `sync_data` ocurre al terminar cada entrada; `sync_all` del directorio, al publicar. [Límites, decodificación y publicación](../../crates/luftlift-rs/src/stream.rs)

### Inferences
- El resultado está más de dos órdenes de magnitud por encima de la meta de 10 MB/s para este caso CPIO y elimina el bucle normal de extracción/escritura como explicación suficiente del descenso observado en la carga larga. No permite descartar presión de CPU, writeback, temperatura o almacenamiento bajo carga prolongada.
- El tiempo corto y el uso de datos altamente repetitivos sintéticos favorecen cachés del kernel. Aunque se llama `sync_data`, no se mide directamente el vaciado físico del dispositivo ni la variación por compresión dvzip. La cifra no es extrapolable al envío real.
- Para una medición más integral sin radio, un siguiente harness podría enviar una carga sintética por loopback TCP y TLS al servidor real con `/Ask` previo válido, medir hasta la respuesta de `/Upload` y verificar tamaño/hash. El benchmark ejecutado aquí es más acotado y no simula esa capa.

### Gaps
- No se midió `/Upload` completo sobre loopback/TLS; el benchmark invoca directamente el mismo `stage`/`commit` desde el test interno.
- No se midieron simultáneamente CPU por núcleo, latencia de sync, temperatura, presión de páginas sucias ni tasas de dispositivo; por ello no identifica techo sostenido ni cuello de botella de hardware.
- No se cubrió el camino dvzip de gran volumen; el benchmark usa CPIO sin comprimir y bytes sintéticos.

## ¿Qué indica la evidencia del diagnóstico y del código sobre el objetivo de 10 MB/s?

### Takeaway
La recepción larga observada fue íntegra, pero su promedio de 4,51 MB/s y la caída de 6,18 a 3,54 MB/s entre extremos no se explican por un umbral de 2 o 4 GiB ni por un trabajo de archivo que crece con el prefijo. Los contadores de llegada a TCP y del archivo bajan juntos; siguen abiertas limitaciones de disponibilidad/pacing del teléfono, radio/USB/driver y backpressure del host.

### Cited Findings
- El archivo de 6 336 258 947 bytes tardó 1404,940 s (4,51 MB/s) y el diagnóstico reporta hash SHA-256 igual al control. Entre los primeros y últimos cuatro minutos medidos, la tasa del parcial cae de 6,18 a 3,54 MB/s. [Diagnóstico largo](../../docs/diagnostico-largo.md)
- El diagnóstico no encuentra una pérdida escalonada de caudal al cruzar 2 ni 4 GiB. Al cruzar 2 GiB, el caudal sube temporalmente; al acercarse a 4 GiB el cambio no es sostenido. [Análisis de umbrales](../../docs/diagnostico-largo.md)
- En los tramos extremos de 240 s, TAP y kernel TCP bajan aproximadamente de 6,63 a 3,77 MB/s y de 6,15 a 3,51 MB/s, respectivamente. El documento advierte que faltan ventana anunciada, `Recv-Q`, RTT, pacing y retransmisiones del teléfono para separar causas. [Agregación, TCP y retorno](../../docs/diagnostico-largo.md)
- La rama `/Upload` es streaming, usa contadores `u64` y no vuelve a copiar el prefijo; el diagnóstico no encuentra una rama de tamaño en 2/4 GiB. La sincronización de datos ocurre al final de cada archivo, por lo que puede afectar el cierre, pero no explica por sí sola una deriva de minutos. [Análisis de implementación](../../docs/diagnostico-largo.md)
- La sexta prueba corta del plan fue 6,63 MB/s, pero el control del 15 de diciembre rindió 3,87 MB/s y otras variantes recientes quedaron entre 3,74 y 4,16 MB/s. La nota del plan señala que 10 MB/s requieren 80 Mb/s útiles y un 51 % más que aquella sexta pasada. [Plan y resultados](../../docs/plan-10-mbs.md)

### Inferences
- La prueba de extracción offline apunta a que el trabajo de aplicación local dispone de mucho margen en este equipo; los datos de recepción real señalan que el límite actual aparece antes o durante la llegada de bytes, aunque una pausa de consumo local puede propagarse hacia atrás por TCP.
- No hay evidencia suficiente para atribuir el descenso a una sola causa ni para afirmar que 10 MB/s sea imposible. El objetivo todavía necesita una repetición larga real con medida de archivo y telemetría coordinadas.

### Gaps
- El benchmark sintético no replica la frecuencia de CPU, perfil térmico, patrón de escritura o duración de una transferencia de 20–25 minutos.
- La traza no captura los parámetros TCP del iPhone ni permite ordenar causalmente pausas del emisor, espera AWDL, entrega USB y consumo/escritura local.

## ¿Cómo debe interpretarse 200 Mbps simétricos frente al enlace AWDL 1x1 en 149 HT40+?

### Takeaway
Los 200 Mbps simétricos de Wi‑Fi normal en otro PC son una referencia de una conexión distinta, no una medición del enlace directo del teléfono. El receptor USB usa una configuración AWDL 1x1 en canal 149 HT40+; la tasa PHY máxima HT40 MCS7 de un flujo citada por los documentos locales es 135/150 Mb/s según GI, y no equivale a caudal útil ni acredita el modo realmente elegido por el iPhone.

### Cited Findings
- El plan describe el enlace normal del otro PC como 200 Mbps simétricos, según el encargo recibido; no localicé ese dato en los documentos del checkout, así que queda como observación externa a este repo y no como resultado verificado aquí. Por conversión de unidades, 200 Mb/s corresponden a 25 MB/s nominales antes de sobrecargas.
- Los documentos identifican el adaptador local como RTL8821CU, en canal 149 HT40+, con un flujo espacial; sitúan el enlace WLAN normal de la radio interna en otra interfaz y aclaran que no revela el canal/ancho negociado por los teléfonos. [Mediciones y entorno](../../docs/velocidad-airdrop.md)
- El máximo HT40 1SS MCS7 se indica como 135 Mb/s con GI largo y 150 Mb/s con GI corto; a HT20 son 65/72,2 Mb/s. Linux calcula esas tasas a partir del modo PHY. [Cálculos y límites de enlace](../../docs/velocidad-airdrop.md); [tabla de tasas PHY de Linux](https://github.com/torvalds/linux/blob/v7.3/net/wireless/util.c#L1377-L1406)
- La tasa PHY es bruta: el plan usa 80 Mb/s útiles como conversión necesaria para un archivo a 10 MB/s, sin contar overhead adicional; 80 Mb/s representan ~59 % de 135 Mb/s o ~53 % de 150 Mb/s. [Meta de caudal](../../docs/plan-10-mbs.md); [tasas HT40 citadas](../../docs/velocidad-airdrop.md)
- El diagnóstico advierte que los descriptores observados con etiqueta 20 MHz carecen de señal y que el subconjunto de tramas etiquetadas 40 MHz sí lleva señal; los histogramas marginales no prueban que sea una transición HT20/HT40. Por tanto, 149 HT40+ describe la configuración local reportada, no una prueba del ancho usado por cada trama del teléfono. [Lectura de métricas PHY](../../docs/diagnostico-largo.md)
- Apple describe AirDrop como transferencia directa entre dispositivos, separada de la conexión normal a Internet; la guía de seguridad de Apple describe cifrado de ese enlace. [Apple Platform Security: AirDrop](https://support.apple.com/guide/security/airdrop-security-secb1c0c5d9e/web)

### Inferences
- Si los 200 Mbps son velocidad del servicio de Internet medida en Wi‑Fi normal, sirven para describir esa ruta PC↔AP/Internet, pero no predicen el caudal del canal directo teléfono↔receptor AWDL. Aun si fueran una medición LAN local, habría que conocer endpoints, protocolo y método para compararla.
- 10 MB/s (80 Mb/s útiles) es nominalmente menor que el máximo PHY HT40 1SS MCS7, pero deja poco margen tras eficiencia MAC/TCP/TLS y ventanas de disponibilidad AWDL. Es factible en principio según la tasa bruta, pero el límite de extremo a extremo no se deduce de esa cifra.

### Gaps
- No se encontró evidencia en el checkout que documente la medición de 200 Mbps simétricos del otro PC, su proveedor, si representa Internet o LAN, ni su protocolo de prueba.
- No se conoce el ancho, MCS/GI ni el reparto temporal negociados por el teléfono durante la recepción concreta; canal y ancho configurados en el adaptador no los sustituyen.
