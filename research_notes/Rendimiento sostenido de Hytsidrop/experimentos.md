# Experimentos A/B mínimos para atribuir 200 Mbps simétricos (RTL8821CU)

## Contexto y premisa a verificar

### Takeaway
La premisa externa ("200 Mbps simétricos en otro PC con RTL8821CU") equivale a ~25 MB/s en ambos sentidos sobre Wi-Fi de infraestructura; no puede asumirse para AirDrop/AWDL en este Fedora porque AWDL es un enlace Wi-Fi directo entre pares, distinto de una LAN Wi-Fi con AP, y las mediciones locales ya muestran un cuello de botella dominado por disponibilidad/radio, no por CPU/disco/HTTP local.

### Cited Findings
- Premisa del encargo: otro PC con RTL8821CU reporta 200 Mbps simétricos (dato aportado por el usuario; no verificado en este repo). — [Encargo de investigación]
- 200 Mbps = 25 MB/s (decimal); 10 MB/s = 80 Mbps. Conversión usada en los planes locales. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md)
- AirDrop usa Bluetooth LE para descubrimiento y Wi-Fi peer-to-peer creado por Apple para transferir datos directamente entre dispositivos, sin AP ni conexión a Internet; la conexión se cifra con TLS. — [Apple Platform Security: AirDrop security](https://support.apple.com/guide/security/airdrop-security-sec2261183f4/web)
- Apple indica que ambos dispositivos deben tener Wi-Fi y Bluetooth activados y estar cerca; AirDrop no es una prueba de throughput de LAN infraestructura. — [Apple: How to use AirDrop](https://support.apple.com/en-us/119857)
- En este equipo la RTL8821CU (rtw88_8821cu, USB, 1 flujo, HT40, 5 GHz ch 149) recibe AirDrop por AWDL; la ruta observada llega a ~6.45–6.82 MB/s en ráfagas favorables y ~3.8–4.5 MB/s en cargas largas/lentas, con pausas AWDL explicando gran parte de la caída. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md), [docs/bandas-iphone.md](../../docs/bandas-iphone.md), [docs/pausas-awdl.md](../../docs/pausas-awdl.md), [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- El control local sin Wi-Fi (loopback TLS, 64 MiB, receptor real) dio mediana 449.54 MB/s (sin compresión) y 149.15 MB/s (zlib aleatorio), muy por encima de 10 MB/s; por eso la prioridad local es radio/transporte, no HTTP/TLS/disco. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- El plan local fija 10 MB/s como objetivo (80 Mb/s útiles; 51% más que la mejor prueba corta) y exige medir bytes guardados/elapsed_ms/1000, con A/B repetidos. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md)

### Inferences
- "200 Mbps simétricos" probablemente describe iperf/LAN infraestructura (AP <-> cliente), no AirDrop/AWDL. Trasladarlo directamente a Hytsidrop es una comparación inválida sin una prueba puente.
- El objetivo de 10 MB/s (80 Mbps) está por debajo de 200 Mbps, pero sigue siendo un objetivo de throughput útil sostenido sobre AWDL; superarlo en iperf LAN no implica superarlo en AirDrop.

### Gaps
- No hay evidencia en el repo de la prueba "200 Mbps simétricos" (herramienta, dirección, tamaño, banda, ancho de canal, distancia, versión de driver/firmware, temperatura, duración). Sin esos datos, la premisa es solo un ancla a confirmar.

## P1. ¿El RTL8821CU en este Fedora puede sostener ~200 Mbps en Wi-Fi infraestructura (LAN propia)?

### Takeaway
Primero aislar el adaptador/driver/host Fedora con iperf3 sobre una LAN Wi-Fi propia (mismo RTL8821CU, mismo SO). Si no alcanza ~200 Mbps simétricos aquí, la diferencia es de host/driver/USB/radio/entorno; si sí los alcanza, el límite observado en AirDrop no es "el USB no da 200 Mbps" sino específico de AWDL/flujo AirDrop.

### Cited Findings
- iperf3 mide throughput de red entre endpoints; por defecto cliente->servidor; `-R` invierte (servidor envía); `--bidir` prueba ambos sentidos simultáneamente; `-P` usa flujos paralelos. — [iperf3 manual (ESnet)](https://software.es.net/iperf/invoking.html), [iperf3.1](https://github.com/esnet/iperf/blob/master/src/iperf3.1)
- iperf3 reporta intervalos, bytes transferidos y bitrate; resultados pueden diferir por dirección y por carga simultánea. — [iperf3 docs](https://software.es.net/iperf/invoking.html)
- La RTL8821CU observada es USB 2.0 (480 Mb/s negociados), 1 flujo espacial, HT20/40, 5 GHz ch 149 HT40+; el bus no es el techo teórico para 48 Mb/s útiles pero sí añade latencia/colas USB. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md), [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md)
- La interfaz interna `wlo1` estaba asociada en 149/80 MHz (otro PHY) y lleva la ruta por defecto; no debe usarse como sujeto de la prueba del USB. — [docs/vht80-rtl8821cu.md](../../docs/vht80-rtl8821cu.md), [docs/awdl-asociacion.md](../../docs/awdl-asociacion.md)

### Diseño A/B mínimo (reproducible)
- **Topología fija (solo equipos propios):** PC Fedora con RTL8821CU (sujeto) <-> AP propio en 5 GHz <-> segundo PC propio por Ethernet (o segundo PC Wi-Fi de referencia). No usar Internet público ni servidores iperf ajenos.
- **Precondiciones idénticas:** mismo AP/canal/ancho (fijar 5 GHz, preferir 149/40 o 80 según soporte real; registrar), misma distancia (<2 m, línea de vista), misma alimentación/puerto USB, mismo SSID, sin otros clientes activos. Registrar: kernel, `rtw88_8821cu`/firmware, canal/ancho negociado, RSSI, temperatura inicial.
- **A (baseline USB en Fedora):** en el segundo PC `iperf3 -s`; en Fedora, forzar que el tráfico salga por la interfaz del USB (bind a IP de esa interfaz). Ejecutar 3 corridas de 60 s: (A1) subida `iperf3 -c <IP-servidor> -t 60 -i 1`; (A2) bajada `-R -t 60 -i 1`; (A3) simultáneo `--bidir -t 60 -i 1`. Repetir con `-P 4` solo como diagnóstico secundario (CPU/colas), no como criterio principal.
- **B (control de infraestructura):** repetir exactamente A pero con la NIC interna/otro adaptador conocido-bueno en el mismo PC/AP/ubicación, o repetir A en el "otro PC" donde se observaron 200 Mbps simétricos. Cambiar una sola variable por vez.
- **Métrica:** bitrate medio y percentil bajo por intervalos de 1 s (`-i 1`), retransmisiones TCP reportadas por iperf3, y estabilidad (desviación entre 3 corridas). Guardar JSON (`-J`) localmente.

### Inferences
- Si A1/A2 sostienen >=200 Mbps (~25 MB/s) pero A3 cae fuerte, el límite es half-duplex/contención/CPU; no es comparable con AWDL unidireccional.
- Si A cae por debajo de 80 Mbps de forma sostenida, el USB/driver/host ya no alcanza el umbral de 10 MB/s ni siquiera en LAN normal.

### Gaps
- No se puede ejecutar iperf3 desde este entorno (sin red/pruebas); falta confirmar el canal/ancho real negociado por la RTL8821CU en modo estación.
- 200 Mbps "simétricos" puede significar A1+A2 por separado o A3 simultáneo; hay que exigir ambas lecturas.

## P2. ¿El techo de LAN se traslada a AWDL/AirDrop (Hytsidrop) o lo limita AWDL?

### Takeaway
Separar "capacidad Wi-Fi del adaptador" de "capacidad del camino AirDrop/AWDL". La prueba puente es: mismo host/adaptador/ubicación; comparar iperf3 LAN (P1) contra recepción AirDrop real con instrumentación existente. Si LAN >=200 Mbps pero AirDrop queda en 3–7 MB/s, la limitación es AWDL/flujo iPhone/receptor, no el máximo bruto del USB.

### Cited Findings
- AWDL opera con ventanas/canales sociales y coexistencia con infraestructura; no es una asociación AP-cliente normal. — [Milan Stute et al., "A Billion Open Interfaces...", USENIX Security 2019 / arXiv 1808.03156](https://arxiv.org/abs/1808.03156)
- En cargas locales, el patrón lento se explica en gran parte por huecos periódicos compatibles con disponibilidad AWDL (familias ~135/205 ms) y no por falta de capacidad bruta en ráfagas. — [docs/pausas-awdl.md](../../docs/pausas-awdl.md)
- El flujo AirDrop observado cae dentro de ráfagas a lo largo de transferencias largas (6.18 -> 3.54 MB/s extremos) sin salto en 2/4 GiB; el descenso ya aparece en llegada a monitor/TCP. — [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- El medidor local existente (`tools/medir_tcp.py`, `tools/medir_colas.py`, RX metrics) registra ventanas de 100 ms, huecos, retry, MCS/ancho observado, EAGAIN, descartes; no captura payloads. — [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md), [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md), [crates/filin-rs/RX-METRICS.md](../../crates/filin-rs/RX-METRICS.md)
- El objetivo de aceptación local para 10 MB/s en el archivo corto de referencia es <=54.67 s (546,691,545 bytes). — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md)

### Diseño A/B mínimo (reproducible)
- **A (LAN iperf3, mismo host):** resultado de P1 en esta máquina, dirección de bajada hacia Fedora (`-R`) y subida, 60 s.
- **B (AirDrop/AWDL real):** mismo adaptador USB/puerto/posición/AP del iPhone fijo (mismo BSSID/canal primario verificado en router), mismo iPhone, mismo video local ya descargado, misma opción de "Preferir originales". Hacer 3 recepciones alternadas por condición cuando se compare una variable; para baseline usar 3 corridas.
- **Controles obligatorios:** registrar hora de aceptación, bytes anunciados/guardados, SHA-256, duración Upload->guardado, MB/s decimal; separar preparación de Fotos/espera de aceptación. No tocar router/canales durante la serie.
- **Variables A/B útiles (una por vez, solo si P1 es bueno):**
  - B1: iPhone asociado a 5 GHz mismo primario 149 vs asociado a 2.4 GHz/otro primario (ya se observó gran efecto).
  - B2: Block Ack on/off (aplicar al reactivar radio, entre corridas).
  - B3: GRO 250 µs vs 500 µs (perfil existente).
  - B4: iPhone 8 vs iPhone 14 Pro Max (mismo archivo por modelo; no comparar archivos distintos como prueba de modelo).
- **Lectura mínima:** calcular MB/s total y también "MB/s sin huecos >65 ms" con el método de `pausas-awdl.md` para distinguir disponibilidad AWDL de tasa dentro de ráfaga.

### Inferences
- Si A >=200 Mbps y B <80 Mbps (10 MB/s) pero "MB/s sin huecos" se acerca a 7–11 MB/s, el cuello es disponibilidad/coexistencia AWDL; no conviene culpar al driver USB como si fuera un límite de LAN.
- Si A ~200 Mbps y B cae también dentro de ráfagas (sin huecos) muy por debajo de 10 MB/s con buen MCS/retry bajo, sospechar retorno TCP/ACK, agregación o ruta RX/TX AWDL.

### Gaps
- No hay captura RF en estas notas; la atribución de canal del iPhone sigue siendo inferencia por secuencias anunciadas.
- El efecto de asociación Wi-Fi del iPhone se observó en series puntuales; falta A/B/A completo con BSSID/canal verificado.

## P3. ¿La caída sostenida se explica por degradación térmica (host/adaptador)?

### Takeaway
La degradación térmica es una hipótesis secundaria para esta carga: el síntoma local dominante es periódico/por régimen (huecos AWDL, cambio intra-ráfaga) y no un escalón térmico claro. Aun así, una prueba A/B de temperatura es barata y separa "se calienta y baja" de "la sesión larga degrada por radio/protocolo".

### Cited Findings
- El diagnóstico largo muestra caída de 6.18 a 3.54 MB/s entre extremos y cambio de régimen cerca de ~2 GiB; no hay salto en 2/4 GiB y reaparecen tramos rápidos después. — [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- La transferencia larga verificada (6,336,258,947 B) tardó 1610.872 s (3.93 MB/s) antes y 1404.940 s (4.51 MB/s) en otra corrida; condiciones no A/B. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md), [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- El plan local propone dos envíos cortos de control (frío y caliente tras carga larga) para distinguir estado térmico/tiempo-dependiente de efecto de archivo largo. — [docs/diagnostico-largo.md](../../docs/diagnostico-largo.md)
- Linux expone contadores de thermal throttling por CPU/paquete (`core_throttle_count`, `package_throttle_count`) y estados en sysfs. — [Linux kernel: Intel thermal throttle](https://docs.kernel.org/admin-guide/thermal/intel_thermal_throttle.html), [Netdata proc.plugin refs](https://learn.netdata.cloud/docs/collecting-metrics/collectors/operating-systems/system-statistics)
- `turbostat` puede mostrar frecuencia/estados de potencia; `cpupower monitor` muestra idle/frecuencia; `s-tui` muestra throttling/frecuencia/temperatura en terminal. — [ArchWiki: CPU frequency scaling](https://wiki.archlinux.org/title/CPU_frequency_scaling), [cpupower-monitor(1)](https://man.archlinux.org/man/cpupower-monitor.1.en), [s-tui](https://amanusk.github.io/s-tui)
- Temperatura de zona térmica y estado de enfriamiento pueden leerse desde sysfs (`/sys/class/thermal/...`) sin modificar configuración. — [Ubuntu/Arch Linux admin docs; sysfs thermal interfaces](https://docs.kernel.org/admin-guide/thermal/sysfs-api.html)

### Diseño A/B mínimo (reproducible, sin sudo)
- **Instrumentación pasiva (antes de la serie):** registrar cada 5–10 s en archivo local: hora, `cat /sys/class/thermal/thermal_zone*/temp` y `type`, `cpupower monitor`/`turbostat` solo si ya están instalados y disponibles sin sudo, contadores `core_throttle_count/package_throttle_count` de sysfs, frecuencia (`scaling_cur_freq`) y carga. No instalar paquetes ni cambiar governors.
- **A (frío):** tras >=10 min en reposo, enviar el archivo corto de referencia (546,691,545 B). Registrar MB/s, huecos y temperaturas inicio/fin.
- **B (caliente):** inmediatamente después de una carga larga real (o tras 15–20 min de transferencia AWDL continua), repetir el mismo archivo corto. Misma posición/red/perfil.
- **A' (recuperación):** repetir el archivo corto tras 10–15 min de enfriamiento.
- **Control cruzado:** repetir A/B con iperf3 LAN (P1) durante 10 min para ver si el enlace infraestructura también degrada con temperatura.
- **Criterio térmico positivo:** caída reproducible A->B >=10% y recuperación B->A' >=8%, acompañada de subida de temperatura y/o aumento de throttle/frecuencia cayendo.
- **Criterio térmico negativo:** A y B similares pero la carga larga cae igual; o la caída coincide con huecos AWDL/secuencia, no con temperatura/throttle.

### Inferences
- Si solo AirDrop largo cae y iperf3 LAN de 10 min se mantiene estable, la degradación es más compatible con sesión/protocolo/radio AWDL que con térmica del host.
- Si ambos (iperf3 y AirDrop) caen tras calentamiento, revisar térmica/energía USB/CPU antes de tocar AWDL.

### Gaps
- No se observó telemetría térmica en las trazas existentes; los logs de kernel revisados no mostraron throttling obvio, pero la ausencia de aviso no prueba ausencia de límite térmico.
- No hay datos de temperatura del iPhone ni del adaptador USB (solo síntomas indirectos).

## P4. Criterios de decisión (incluido 10 MB/s)

### Takeaway
Decidir por árbol de evidencia: primero capacidad LAN del RTL8821CU en Fedora, luego traslado a AWDL, luego térmica. El umbral 10 MB/s (80 Mbps) es el mínimo práctico solicitado; 200 Mbps (25 MB/s) es el ancla externa a validar.

### Cited Findings
- Meta local: 10 MB/s sostenidos = 80 Mb/s útiles; archivo corto de referencia debe quedar <=54.67 s; validar luego en carga larga >=10 MB/s promedio. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md)
- Medición canónica local: bytes guardados / elapsed_ms / 1000 (MB/s decimal), desde /Upload hasta guardado. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md), [docs/velocidad-airdrop.md](../../docs/velocidad-airdrop.md)
- Variabilidad observada es alta: misma configuración produjo 3.80–6.63 MB/s en series distintas; se requiere repetir y alternar A/B. — [docs/plan-10-mbs.md](../../docs/plan-10-mbs.md), [docs/pausas-awdl.md](../../docs/pausas-awdl.md)

### Matriz de decisión
| Resultado observado | Decisión |
|---|---|
| P1 LAN en Fedora >=200 Mbps simétricos estable (3 corridas, 60 s) y P3 sin caída térmica | El adaptador/host puede 200 Mbps en infraestructura; la brecha con AirDrop es AWDL/coexistencia/protocolo. No buscar "más MHz CPU" ni culpar USB por bruto. |
| P1 LAN en Fedora 80–199 Mbps estable | Cumple/roza 10 MB/s en LAN pero no valida 200 Mbps; tratar 200 Mbps como no reproducible en este host/entorno. Aceptar 10 MB/s solo si AirDrop también lo sostiene. |
| P1 LAN en Fedora <80 Mbps sostenidos | No cumple el equivalente de 10 MB/s ni en LAN; problema de host/driver/USB/canal/RF antes de AWDL. Priorizar P1 (canal, antena, puerto USB, driver, energía). |
| P1 bueno, B (AirDrop) <10 MB/s pero "sin huecos" >=10 MB/s | Cuello de disponibilidad AWDL (asociación/canal/contención). Mantener perfil; optimizar coexistencia, no ancho/TCP a ciegas. |
| P1 bueno, B <10 MB/s también "sin huecos" | Cuello dentro de ráfaga (MCS/retry/retorno/aggregación/CPU). Usar RX metrics/colas para siguiente palanca. |
| A/B/A térmico muestra caída y recuperación >=10%/8% | Confirmar degradación térmica/energía; corregir enfriamiento/USB power antes de concluir límite de radio. |
| Sin caída térmica y sin reproducción de 200 Mbps en ningún escenario | Marcar premisa externa como no trasladable a este Fedora con evidencia; reportar rango real observado. |

### Criterios de aceptación/rechazo
- **Acepta "se traslada 200 Mbps al Fedora"**: P1 >=200 Mbps en ambas direcciones (y documentado si también en `--bidir`) por 3 corridas de 60 s, sin throttling.
- **Acepta "cumple 10 MB/s en AirDrop"**: mediana >=10 MB/s en 3 recepciones del archivo corto (<=54.67 s) y media >=10 MB/s en una carga larga validada, sin pérdida de integridad/descubrimiento.
- **Rechaza traslado**: P1 <80 Mbps o AirDrop <10 MB/s con controles repetidos; reportar cuál etapa falla.
- **Inconcluso**: variación grande entre corridas, cambio de BSSID/canal del iPhone, o falta de verificación de asociación/canal. No declarar causa.

### Gaps
- Falta una corrida iperf3 real en este Fedora con el RTL8821CU para cerrar P1.
- Falta repetir el A/B de coexistencia con primario/BSSID del iPhone verificado.
- No hay métrica de temperatura del dongle USB; solo inferencia indirecta.
