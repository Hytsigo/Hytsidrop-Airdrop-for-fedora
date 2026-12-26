# Medidores locales (`medir_tcp.py`, `analizar_bandas.py`, `medir_colas.py`): pruebas y errores de medición

Sub-agente de pruebas. Todo se ejecutó en local con `python3 -B` (sin escribir bytecode), sin sudo, sin red externa de pruebas, sin carga y sin modificar archivos de usuario ni código. Única escritura: este archivo de notas.

## ¿Pasan las pruebas internas existentes?

### Takeaway
Sí: las 6 pruebas de `tools/test_medir_tcp.py` y `tools/test_analizar_bandas.py` pasan en Python 3.14.10. El descubrimiento automático con `unittest discover` falla porque `tools/` no es un paquete importable (no hay `__init__.py`); los tests hay que lanzarlos por nombre de módulo desde la raíz del repo.

### Cited Findings
- `python3 --version` → `Python 3.14.10`.
- `python3 -B -m unittest tools.test_medir_tcp tools.test_analizar_bandas -v` → `test_filter ok`, `test_socket_gauges ok`, `test_transfer ok`, `test_unavailable_counters ok`, `test_clock_reset ok`, `test_pauses_and_overlapping_peers ok`; `Ran 6 tests in 0.005s` / `OK`.
- `python3 -B -m unittest discover -s tools -p 'test_*.py' -t . -v` → `ImportError: Start directory is not importable: '.../tools'`. Causa: `tools/` no tiene `__init__.py` y el descubridor de `unittest` exige un paquete.
- Los tests importan con `from tools import medir_tcp as meter` / `from tools.analizar_bandas import sessions, summarize` ([tools/test_medir_tcp.py:7](../../tools/test_medir_tcp.py#L7), [tools/test_analizar_bandas.py:3](../../tools/test_analizar_bandas.py#L3)), así que deben correrse desde la raíz del repo.

### Inferences
- La forma soportada hoy es `python -m unittest tools.test_medir_tcp tools.test_analizar_bandas`; conviene documentarlo o agregar `tools/__init__.py` si se quiere `discover`.

### Gaps
- No hay test para `medir_colas.py` (no existe `test_medir_colas.py`).

## ¿El cálculo de pausas y ventanas (`analizar_bandas.summarize`) es correcto?

### Takeaway
En los casos sintéticos el cálculo es aritméticamente correcto: selección de ventanas, suma y mediana de pausas, tasas y familias de huecos coinciden con lo esperado. Hay dos matices reales: la mediana de tasas no pondera por duración, y el límite inferior de pausas es estricto (`> 65 ms`), por lo que un hueco de exactamente 65 ms se descarta aunque el campo se llame `gaps_65_250_ms`.

### Cited Findings
- Filtro de pausas: solo se cuentan ventanas con `65000 < rx_gaps.max_us <= 250000` ([tools/analizar_bandas.py:41](../../tools/analizar_bandas.py#L41)). Prueba sintética con `max_us` = 65000 / 65001 / 250000 / 250001 → `gaps_65_250_ms` = `[0, 1, 1, 0]`: 65 000 µs exactos quedan fuera y 250 000 µs exactos entran. Familias: `[(65,90),(120,160),(185,230)]` ([tools/analizar_bandas.py:63](../../tools/analizar_bandas.py#L63)) dejan sin clasificar los rangos 90–120, 160–185 y 230–250 ms.
- `gap_sum_s = sum(gaps)/1000` sumando milisegundos → segundos: el test existente espera `0.409` para pausas 70+135+204 ms, y pasa.
- Selección de ventanas por `radio_ms` del primer/último parcial ±1100 ms ([tools/analizar_bandas.py:30](../../tools/analizar_bandas.py#L30)); un test con ventanas fuera de rango confirma que se excluyen.
- Tasas: solo intervalos con `0 < dt <= 2000 ms` y `size >= 0` ([tools/analizar_bandas.py:47](../../tools/analizar_bandas.py#L47)). Sintético con dt = 1000, 3000 y −1000 ms → `partial_median_MB_s = 2.0`, es decir se ignora el intervalo > 2 s y el de bytes negativos.
- Mediana vs. tasa agregada: intervalos 1 s/1 MB y 2 s/10 MB → `partial_median_MB_s = 3.0`, pero la tasa agregada es `11 MB / 3 s = 3.667 MB/s`. La mediana no pondera por duración.
- `sequences` deduplica por muestra con `{tuple(s) ...}` y cuenta con `Counter` ([tools/analizar_bandas.py:36](../../tools/analizar_bandas.py#L36)): el test con dos secuencias repetidas `[149,6]` da `([149, 6], 2)`, correcto para “peers que coexisten”.
- `sessions` corta cuando `start_ms` disminuye ([tools/analizar_bandas.py:21](../../tools/analizar_bandas.py#L21)). Sintético `[5,5,4,9]` → `[[5,5],[4,9]]`: un reinicio de reloj con el mismo valor exacto (p. ej. `5→5`) no se detectaría como sesión nueva.

### Inferences
- `partial_median_MB_s` sirve como indicador típico pero no como caudal sostenido; para el segundo conviene usar `Σbytes/Σtiempo`. Incluye intervalos de tamaño 0 (parones) pero descarta los de dt > 2 s (parones largos), lo que empuja la mediana en direcciones opuestas.
- Si se suman todas las líneas de salida de `main`, las ventanas de radio pueden contarse dos veces entre grupos activos separados por menos de ~2,2 s (±1100 ms), afectando agregados como `tcp_observed`, `acks`, `frames`, `retry`.

### Gaps
- No se probó con capturas reales (`colas.jsonl`/`radio.jsonl`); todo fueron datos sintéticos.

## ¿La interpretación de colas y los cambios de contador (`medir_tcp`) es correcta?

### Takeaway
Sí en lo esencial. `Recv-Q` se toma de la primera columna, `skmem` provee `rmem_alloc`/`rcv_buf`, los medidores (_gauges_) se excluyen de los deltas, y un contador que retrocede (reinicio) se descarta en vez de generar un delta negativo. El formato real de `ss -HtinmO` en esta máquina confirma que los contadores vienen en la misma línea que la dirección, como asume `parse_ss`.

### Cited Findings
- `parse_ss` exige exactamente una fila con `%awdl0]:` ([tools/medir_tcp.py:67](../../tools/medir_tcp.py#L67)). Sintético: dos sesiones simultáneas → `{}`; dirección con `%lo` → `{}`.
- Cola y `skmem`: línea `7 42 [fe80::1%awdl0]:8771 skmem:(r5,rb6,t0) bytes_received:99 rcv_space:7 rcvmss:8` → `{'recv_q': 7, 'rmem_alloc': 5, 'rcv_buf': 6, 'bytes_received': 99, 'rcv_space': 7, 'rcvmss': 8}`. La columna de envío (42) se ignora correctamente.
- `delta` con `before={bytes_received:1000, data_segs_in:5, recv_q:4, rmem_alloc:900, rcv_space:50, rcvmss:10}` y `after={bytes_received:900, data_segs_in:9, recv_q:1, rmem_alloc:100, rcv_space:70}` → `{'data_segs_in': 4}`: `bytes_received` se descarta por retroceso, los medidores se filtran y `rcvmss` ausente se omite ([tools/medir_tcp.py:101](../../tools/medir_tcp.py#L101)).
- `host_counters` sin cgroup → devuelve lo parcial `{'dirty_kib': 4, 'writeback_kib': 2}` sin excepción. Con un `/proc/<pid>/stat` sintético y `comm=filin` → `{'filin_cpu_ms': 1500}` (utime=100, stime=50, `SC_CLK_TCK=100`); con `comm=bash` → `{}`.
- Evidencia real de `ss`: con un socket TCP local (127.0.0.1) y `ss -HtinmO state established`, cada socket sale en una sola línea que incluye dirección y contadores (`skmem:(...)`, `bytes_received`, `data_segs_in`, `rcvmss`, `rcv_space`, ...). `rcv_ooopack` normalmente no aparece; por eso `parse_ss` lo fija a 0 cuando existe `data_segs_in` ([tools/medir_tcp.py:78](../../tools/medir_tcp.py#L78)).
- `medir_colas.partial_size` solo mide si hay exactamente un `.hytsidrop-*.part` ([tools/medir_colas.py:21](../../tools/medir_colas.py#L21)); con varias subidas concurrentes devuelve `None` (muestra ambigua descartada).

### Inferences
- `parse_ss` depende de una sola conexión establecida en el puerto local 8771 y de dirección IPv6 link-local con ámbito `%awdl0`; con varios peers o con IPv4 devolverá `{}` y `tcp_delta` quedará vacío aunque el TAP siga recibiendo.

### Gaps
- No se pudo probar en `awdl0` real (no existe en esta máquina), así que el filtro `%awdl0` solo se validó con líneas sintéticas y con `ss` real sobre loopback.

## ¿Qué errores de medición o límites hay que reportar?

### Takeaway
No hay fallos funcionales de cálculo, pero sí varios límites que pueden sesgar o cortar la medición sin avisar: reinicios de contador silenciosos, segmentación de la captura cuando `ss` deja de ver el socket, dependencia de un único `.part`, y contadores acumulados sin delta entre registros.

### Cited Findings
- Reinicio de contador a mitad de transferencia: con `rx_bytes` subiendo y luego bajando, `measure()` descarta los bins viejos (el registro final tuvo `bins_B = [10000]*10`, `tap_MB_s = 0.1`, `tcp_delta = {'bytes_received': 100}`), pero imprime un segundo `TCP inicio` **sin** un `TCP fin` intermedio: dos `TCP inicio` seguidos ([tools/medir_tcp.py:136](../../tools/medir_tcp.py#L136)).
- Si `ss` deja de ver el socket mientras `rx_bytes` sigue creciendo, tras 2 registros se imprime `TCP fin` y se detiene aunque el tráfico continúe; luego se reabre con otro `TCP inicio`. Salida real del sintético: `['TCP inicio', record, record, 'TCP fin', 'TCP inicio']` (lógica `idle` en [tools/medir_tcp.py:159](../../tools/medir_tcp.py#L159)). La medición queda partida en segmentos.
- `delta` omite en silencio cualquier contador que retroceda, sin marca de “reinicio” en el registro JSON ([tools/medir_tcp.py:101](../../tools/medir_tcp.py#L101)).
- `host_counters()` emite valores absolutos por registro (`dirty_kib`, `writeback_kib`, `io_*_us`, `*_cpu_ms`); el consumidor debe diferenciarlos. La ruta de cgroup está fijada a `hytsidrop@usb.service` ([tools/medir_tcp.py:24](../../tools/medir_tcp.py#L24)), así que otras instancias no obtienen CPU.
- `analizar_bandas` calcula `tx_drops = último - primero` sin proteger contra reinicio ([tools/analizar_bandas.py:67](../../tools/analizar_bandas.py#L67)): un reinicio de `tx_dropped` daría un valor negativo.
- `medir_colas.sample()` depende de `http://127.0.0.1:9930` (timeout 1 s) y de leer `gro_flush_timeout`; si algo falla, `main()` descarta la muestra completa de ese segundo ([tools/medir_colas.py:74](../../tools/medir_colas.py#L74)).
- En `measure()`, `tap_MB_s = Σbytes / Σdt / 1e6` es correcto (promedio ponderado), pero un `Σdt = 0` provocaría división por cero; con `sleep(0.1)` real no ocurre ([tools/medir_tcp.py:147](../../tools/medir_tcp.py#L147)).
- Umbral de inicio `current - previous >= 65536` en una encuesta de 0,5 s ([tools/medir_tcp.py:125](../../tools/medir_tcp.py#L125)): un arranque lento (< 64 KiB en 0,5 s) no se detectaría como inicio.

### Inferences
- Para sostener mediciones largas conviene: (a) emparejar `inicio/fin` o marcar reinicios, (b) registrar un flag cuando un contador retrocede, (c) guardar deltas además de absolutos de `host`, y (d) no tratar `TCP fin` como fin real mientras `rx_bytes` siga subiendo.
- Los sesgos de la mediana de tasas y de doble conteo de ventanas son más relevantes para conclusiones de “MB/s sostenido” que cualquier error de suma.

### Gaps
- No se ejecutó `measure()` contra un iPhone/`awdl0` real; los umbrales (64 KiB, 1100 ms, 2 s, familias de pausas) no están calibrados con tráfico real en esta sesión.

## ¿Qué falta cubrir en pruebas?

### Takeaway
La cobertura actual valida parseo, deltas, host counters y una transferencia feliz, más sesiones y un resumen de bandas. Faltan casos de reinicio de contador en `measure()`, múltiples filas de `ss`, CPU por `stat`, límites exactos de pausas, ponderación de tasas y reinicios de `tx_dropped`.

### Cited Findings
- Casos cubiertos hoy: filtro de interfaz, medidores de socket, contadores de host no disponibles, transferencia completa ([tools/test_medir_tcp.py:10](../../tools/test_medir_tcp.py#L10)); reinicio de reloj y pausas/peers solapados ([tools/test_analizar_bandas.py:6](../../tools/test_analizar_bandas.py#L6)).
- Casos que esta sesión verificó a mano y no están en tests: reinicio de `rx_bytes` a mitad de transferencia (bins descartados, doble `TCP inicio`), `ss` vacío con tráfico creciente (corte tras 2 registros), dos filas de `ss` → `{}`, CPU `filin_cpu_ms`, límites 65000/65001/250000/250001 µs, mediana vs agregado, `tx_dropped` con reinicio.

### Inferences
- Agregar estos casos como tests evitaría regresiones, sobre todo el de reinicio de contador y el de multi-socket, que cambian el significado de los datos emitidos.

### Gaps
- No se propusieron ni escribieron tests nuevos (la tarea pedía no modificar archivos salvo estas notas).
