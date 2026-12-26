# Envío AWDL con la RTL8821CU sin estación registrada

## Carga al iPhone 14 estándar

El 26 de diciembre a las 08:42, el envío iniciado en la aplicación terminó con **HTTP 200 en 16,637 s**. Se contabilizaron 61 227 027 bytes originales, 61 222 731 de cuerpo y **3,680 MB/s** de archivo. El tiempo va desde el inicio de la carga hasta la respuesta de `/Upload`, sin incluir la aceptación. A los 15 s TCP había confirmado 55 712 657 bytes. El perfil adaptativo pasó de OFDM24 a pares HT40 y volvió a OFDM24 al terminar.

El módulo seleccionó 31 059 tramas, de las que 13 461 superaban 1600 bytes. Hubo 13 461 liberaciones tempranas, 31 059 finalizaciones USB, 127 por encima de 20 ms y cero errores registrados. La ejecución anterior con el controlador de fábrica se interrumpió. Su avance a los 60,18 s fue de 28 759 054 bytes confirmados por TCP (0,478 MB/s). Faltó la respuesta final, por lo que ese dato parcial no sirve para calcular un factor de mejora entre dos cargas completas.

La meta de 10 MB/s sostenidos sigue pendiente. La carga del teléfono usó el perfil base con el módulo experimental, antes de las variantes de cola que se describen a continuación.

## Pruebas de cola del 26 de diciembre

[Registro de la carga y las cuatro series físicas](../reports/usb-colas-2026-12-26.json). Las series usaron exclusivamente las dos radios propias en el mismo canal. La USB emitió tramas sintéticas unicast HT40 MCS7 de guarda larga dirigidas a la PCIe, con identificadores aleatorios y EtherType experimental 0x88b5. No contenían IP ni archivos. Se comparó el cuerpo completo desde el monitor temporal de la PCIe, contando una sola vez cada posición. Las medianas de ráfagas completas excluyen el primer paquete y miden el intervalo desde la primera hasta la última posición única observada. Cada subtrama grande aporta 1446 bytes sintéticos. Los intervalos entre ráfagas y los mensajes cortos no suman bytes útiles. Los contadores del módulo son acumulativos desde la carga. El observador se retiró después de cada serie.

- `localbudget` alternó 16 ráfagas de 192 pares en una cola compartida. Se observaron los 3072 pares. Las medianas fueron 3,41 MB/s con 64 KiB y 3,65 MB/s con 192 KiB.
- `mix1` y `mix2` alternaron 18 ráfagas de 160 tramas por serie. Cada grupo de 16 incluía ocho individuales grandes, siete pares y una individual corta. La primera serie conservó los sockets y la segunda los renovó en cada ráfaga. Se limitó la espera de escritura a 450 ms y se dejó de enviar tras superar un segundo. Las colas tenían 64 KiB efectivos cada una. En `split` se usó un segundo socket para datos grandes. En `old` y `ack` se usó el mismo socket para todas las tramas.

| Configuración sintética | Completas con sockets reutilizados | Completas con sockets nuevos | Posiciones observadas / previstas |
|---|---:|---:|---:|
| `old`, individuales sin ACK de enlace | 1/6 | 1/6 | 779/1920 |
| `ack`, ACK también para individuales grandes | 6/6 | 6/6 | 1920/1920 |
| `split`, ACK y colas separadas | 6/6 | 6/6 | 1920/1920 |

Las 779 tramas aceptadas en el control se observaron todas. Las restantes no se llegaron a inyectar. Separar las colas no mostró ventaja clara sobre el ACK con una sola cola. En `depth` se repitió la mezcla con ACK, sockets nuevos y envío no bloqueante con pausas de 250 µs tras EAGAIN. Las 18 ráfagas se completaron. Las medianas fueron 2,46, 2,51 y 3,05 MB/s con 64, 128 y 192 KiB respectivamente. Hubo 1548 finalizaciones USB por encima de 20 ms en la serie, sin desglose por tamaño. Una cola mayor puede dejar más datos pendientes al cambiar la disponibilidad del teléfono.

En la red virtual aislada de 120 Mbit/s, `bash tools/bench_filin_queue.sh --pairs` verificó orden y contenido de 24 576 pares con cero descartes. La media de dos pasadas fue 11,77 MB/s en la base y 13,83 MB/s con la cola ampliada o separada. El ensayo usa disponibilidad permanente, comprueba serialización, sockets y restauración del tamaño de cola. Carece de radio y de sesión AirDrop.

## Integración optativa con el servicio USB

El [instalador](../tools/install-usb-rapido.sh) es independiente de la instalación normal. Tras compilar y validar los artefactos de confianza de la sección de ensayo, con el adaptador en reposo, se instala una vez mediante `sudo bash tools/install-usb-rapido.sh "$ko"`. Se niega a sobrescribir una instalación previa. Guarda sus archivos en `/usr/local/libexec/hytsidrop/usb-rapido/` y añade `50-usb-rapido.conf` solo a `hytsidrop@usb.service`. No modifica el árbol de módulos del sistema ni activa la radio al arrancar el equipo.

Al activar manualmente la USB, [el script de sesión](../tools/usb-rapido) comprueba el kernel exacto, la política de módulos, la ABI, los módulos de fábrica, la ruta por wlo1 y que la única RTL8821CU esté libre. Un entorno incompatible conserva el inicio habitual. Si cumple las condiciones, cambia solo el transporte USB y recarga su controlador de dispositivo. Publica el selector adaptativo tras verificar 149/HT40+ y MTU 3900 en mon0. La activación puede añadir unos 15 s. Al detener el servicio, retira el selector propio y devuelve el controlador de fábrica si la interfaz está libre. Si otra conexión ocupa la USB, conserva el módulo hasta reiniciar el equipo. Se comprobó el ciclo de reinicio en este host. La nueva activación pasó la comprobación que exige módulos originales.

Para omitir el perfil en la siguiente activación manual se puede crear `sudo touch /etc/hytsidrop-usb-rapido.disabled`. Para recuperarlo se retira esa marca. Esperar siempre al fin de las transferencias antes de cambiar de perfil. No superponer los ensayos transitorios del controlador ni el de BA a la sesión rápida.

Las variantes de diagnóstico usan marcas temporales propiedad de root en `/run/hytsidrop-usb-rapido/`. Se consultan cada 100 ms y se borran al detener el servicio. El perfil base arranca sin ellas. Solo cambiar las marcas con AWDL en reposo y el selector en `auto:00000`.

- `single-ack` solicita ACK de enlace también en individuales grandes del puerto TCP ya promovido a HT40, permitiendo al controlador liberar el búfer al completar USB.
- `burst` requiere `single-ack`. Amplía de 64 a 192 KiB efectivos el socket de monitor al detectar datos grandes de esa carga. Se restaura al cambiar el selector o en la primera revisión tras 250 ms de inactividad. No cambia los límites globales de Linux.
- `retain-pair` conserva un par bloqueado mientras sigan válidas las secuencias. Si cambia la secuencia o persiste la saturación, reintenta las dos tramas originales en orden.
- `data-socket` separa las tramas de carga elegibles en un socket de solo transmisión. Desactiva la ampliación de la cola compartida. Las dos últimas opciones se mantienen desactivadas en esta campaña con el teléfono.

### Control posterior al arranque rápido

El 26 de diciembre a las 09:40:52 (UTC−05:00), /Upload pidió HT40 desde el inicio, sin fallback hasta terminar. El iPhone 14 estándar devolvió HTTP 200: 61 227 027 bytes originales en 15,744 s (3,89 MB/s). El TCP confirmó 4,48 MB/s en 0–0,5 s, 3,55 MB/s en 2–5 s y 4,00 MB/s en 5–15 s; estos intervalos cuentan bytes TCP (incluyen TLS), no bytes útiles de archivo. Las cinco pausas de agregación por solapamiento duraron aproximadamente 0,355 s en total y siguieron admitiendo individuales. `AWDL pair wait probes=8 hits=0` mide el lookahead de TAP, no la negativa a inyectar un par ya formado. El binario de esa carga no permitió reconstruir dicha negativa a partir del journal ni de `/rx-metrics` (que registra Hold para otras rutas).

En la versión instrumentada, `AWDL adaptive pair totals` al salir del puerto de carga distingue pares estándar aceptados de entrada (`sent`), frenados por la compuerta de disponibilidad (`hold_awdl`), frenados por EAGAIN/EWOULDBLOCK (`hold_would_block`) u otro resultado (`other`). Con `retain-pair`, `held` cuenta las copias especulativas preservadas y `recovered` las aceptadas al reintentar; `seq_changed`, `exhausted` y `rejected` cuentan retornos al camino base. Los totales son por activación del selector, no son ACK ni recepción en el aire. En desktop, `/Upload steady` añade una línea por segundo a partir de 6 s: `delta_acked / interval`, retransmisiones y tiempos limitados por receptor/búfer (contadores de Linux), más tramas TCP pendientes en el instante de muestreo. Calcular con el intervalo real; combinar con bytes originales, tiempo y HTTP final para medir caudal útil.

**Modelo sin radio:** `cargo test --offline -p filin-rs modeled_pair_retention -- --nocapture` ejercita agregación, secuencia, compuerta y reintento de producción con 8192 segmentos verificados byte a byte y en orden, una cola modelada de 64 KiB, completados con variación, ventanas de ausencia y anuncios que consumen secuencias. Con servicio simulado de 680 µs/par y 640 µs/individual y una ausencia por 16 EAW, retener dio 2,030 → 2,314 MB/s con entrada continuamente en cola, 2,387 → 3,642 en el escenario intermedio y 3,502 → 3,503 sin EAGAIN. La cola y su tiempo de servicio son hipótesis, no una medida del teléfono. En privado, `bash tools/bench_filin_queue.sh --pairs` confirmó de nuevo 24 576 pares en orden y sin descartes, con 11,74–11,91 MB/s en la cola base a 120 Mbit/s, sin AWDL físico. Para alcanzar 10 MB/s haría falta entregar un par por ~276 µs de media (dos cargas de 1378 bytes), incluidos silencios y pérdidas. La mediana física previa de 3,45 MB/s equivale a ~799 µs/par; conservar unos pares adicionales no reduce por sí solo ese tiempo de servicio. Si el control registra pocos Hold recuperables, priorizar comprobar una ruta de **A-MPDU/Block Ack TX real**, antes de otra carga al iPhone: en una ventana de mantenimiento independiente, entre radios propias, tramas sintéticas numeradas, observador independiente y bitmap BA que confirme varios MPDU por referencia, bytes únicos y tiempo sostenido. Exigir el incremento físico frente a pares HT40; un descriptor, completado USB o ADDBA por sí solo no acredita esa ruta (véase [el diagnóstico BA](ba-tx-resultado.md)).

**Preparación reversible para un operador autorizado.** Desde la raíz, compilar y anotar SHA-256 en cuenta de usuario; ejecutar el script siguiente **desde una terminal root autorizada** y solo con AWDL en reposo. No reinicia servicios, no cambia radios y conserva el propietario/contexto del binario. No enviar desde que se abre la ventana de preparación hasta restaurar el perfil y pasar `check`.

```sh
cargo build --offline --release -p filin-rs
sha256sum target/release/filin

# Terminal root, directorio del proyecto, con la ruta y SHA-256 verificados:
bash tools/filin-pair-profile.sh check
bash tools/filin-pair-profile.sh stage /ruta/verificada/target/release/filin SHA256_VERIFICADO
```

`stage` conserva el original como `filin.before-pair-metrics` y solo sustituye el ejecutable en disco. La sesión en marcha sigue con su binario previo. Tras el siguiente ciclo de activación de la USB, hecho aparte en una ventana de mantenimiento, ejecutar `bash tools/filin-pair-profile.sh baseline` y luego `check`: restituye `single-ack`, deja `burst`, `data-socket` y `retain-pair` apagados, y las dos huellas de `check` deben coincidir con el artefacto compilado. Comprobar en el journal `AWDL adaptive HT40 single-frame ACK enabled=true` antes de medir el control. Solo después del control, un A/B puede usar `retain-on` y `retain-off` del mismo script; comprobar `AWDL adaptive HT40 retain pair enabled=true/false` en el journal antes de cada brazo. Comparar intervalos sostenidos y exigir HTTP 200 e integridad también en el control. `restore` repone el respaldo sin tocar el proceso en curso; el respaldo vuelve a ejecutarse en el siguiente ciclo, tras el cual también se aplica `baseline`.

Para desplegar **el artefacto de esta campaña** en una sola operación, desde el checkout revisado y una sesión root autorizada, ejecutar `bash tools/deploy-filin-pair-baseline.sh`. Usar este flujo en vez de `stage`, no después: requiere el perfil rápido activo con `single-ack` y las demás variantes apagadas, sin respaldo previo. Comprueba el reposo, bloquea temporalmente solo conexiones TCP nuevas en `awdl0` y vuelve a comprobar antes de reiniciar únicamente `hytsidrop@usb.service`. Verifica la huella del proceso nuevo, el receptor, el journal y la ruta por `wlo1`. Conserva el respaldo y lo repone si falla la verificación; solo reinicia para volver al binario anterior cuando es seguro. Para volver al binario anterior tras un despliegue exitoso, ejecutar el mismo script con `restore`.

## Medición inicial entre radios del 26 de diciembre de 2026

La radio interna RTL8821CE observó la RTL8821CU del mismo PC en 5745 MHz. El controlador de Fedora 43, kernel 7.3.4-100.fc43.x86_64, transmitió las 32 tramas unicast de control a 6 Mbit/s. Se solicitaron ocho sin tasa explícita, ocho a 24, ocho a 54 y ocho HT40 MCS7. Con el [parche USB](../patches/rtw88-usb-awdl-rates.patch) se observaron respectivamente ocho a 6, ocho a 24, siete a 54 y ocho a HT40 MCS7 con guarda larga. El observador no registró la trama restante.

La prueba física usó datos sintéticos sin IP, exclusivamente entre las dos radios locales. La radio interna permaneció en su canal 149/80. El monitor temporal recibió las tramas sobre la primaria común y se retiró al terminar. No se guardaron capturas ni se transfirieron archivos. No hubo iPhone, recepción por una aplicación, sesión BA, TLS ni confirmación HTTP en esta prueba.

### Retención del búfer de envío

Mismo módulo con `awdl_rates=1` en cuatro ventanas alternadas. El control conservó los informes por trama. La variante activó `awdl_release=1`. Cada serie usó un socket AF_PACKET nuevo con 64 KiB efectivos y cuatro ráfagas de hasta 128 tramas en orden par, individual, individual, par, con 500 ms de separación. Una espera agotada de 450 ms interrumpía esa ráfaga. Se verificaron los cuerpos sintéticos completos, identificados por serie y posición, desde la radio independiente. El registro cuenta cada posición una sola vez.

| Ventana | Ráfagas completas | Esperas agotadas | Tramas observadas / aceptadas | Completadas por USB tras más de 20 ms |
|---|---:|---:|---:|---:|
| Control 1 | 1 de 8 | 7 | 334 / 334 | 0 |
| Liberación 1 | 12 de 12 | 0 | 1536 / 1536 | 63 |
| Control 2 | 3 de 12 | 9 | 628 / 628 | 0 |
| Liberación 2 | 12 de 12 | 0 | 1536 / 1536 | 80 |

[Registro de las 44 ráfagas](../reports/usb-rates-2026-12-26.json). Las ráfagas incompletas se deben a que el socket no admitió más tramas antes del plazo. Todas las tramas aceptadas pasaron por el callback USB sin error y seguían cargadas a su socket en ese momento. En la variante se marcaron las 3072 para liberación. Hubo 143 completados de más de 20 ms, un posible desplazamiento de la espera hacia USB. En ensayos exploratorios anteriores también hubo bloqueos con la liberación activada. El resultado no garantiza que hayan desaparecido.

En las 12 ráfagas completas de pares con liberación, la mediana observada fue **3,45 MB/s** y el intervalo 2,12–5,37 MB/s. En las 12 individuales fue 1,98 MB/s, entre 1,33 y 3,81 MB/s. Para cada ráfaga se dividieron los bytes sintéticos de las tramas posteriores a la primera por el tiempo entre la primera y la última observación única. Cada subtrama aportó 1446 bytes de relleno. Se excluyen pausas entre ráfagas, esperas previas y posteriores e intentos sin observación. El control solo completó cuatro ráfagas individuales. No se puede inferir un factor de aceleración para AirDrop con estos datos.

## Alcance y limitaciones

- El cambio se aplica dentro de `rtw88_usb` antes de construir el descriptor. Se conserva el controlador de la PCIe y el núcleo común de rtw88. Ambas opciones están desactivadas por defecto. Se exige la RTL8821CU, IBSS local, HT40+ en 149, origen propio, BSSID AWDL, datos unicast inyectados con petición explícita compatible, ausencia de estación y valores iniciales del controlador sin tasa forzada. Se conserva el fallback de radio.
- La retirada anticipada se limita a paquetes elegibles de al menos 1024 bytes. Conserva la política de ACK de enlace y excluye las solicitudes de estado o marcas de tiempo incompatibles. Omite el informe de firmware y libera el original al terminar la operación USB sin acreditar ACK. Se pierde ese diagnóstico por trama. El contador `oversize` mide longitud superior a 1600 B, sin inferir el tipo de agregación.
- El módulo es experimental y local. En estas ventanas se cargó temporalmente. El intercambio interrumpe la USB. Durante varios intercambios el kernel registró reinicios USB y errores transitorios de firmware. El servicio se recuperó y el identificador del módulo original coincidió al restaurarlo. Una ejecución preliminar acabó con error de sintaxis al editar el script en uso. La copia de restauración independiente funcionó. Las cuatro ventanas de la tabla acabaron con restauración correcta.
- El emisor instalado conserva el [ajuste de cola TCP](rendimiento-envio-local.md) aunque no se cargue el módulo. El objetivo de 10 MB/s sostenidos sigue pendiente. Para evaluarlo se necesita una carga autorizada y completa en el iPhone 14 estándar, con bytes útiles, tiempo, pausas y HTTP final. La [ruta BA](rtw88-usb-release.md) requiere una estación registrada y se evalúa por separado.

## Validación y ensayo reversible

Desde la raíz, con las fuentes locales y el árbol de desarrollo de Fedora preparados en `target/diagnostico`. La compilación compara la sección `.text` de una recompilación de referencia con la del módulo original. Se omite BTF si falta vmlinux.

```bash
cargo build -p filin-rs --release --offline
ko=$(bash tools/build_usb_rates.sh)
python3 -IB tools/check_usb_rates.py "$ko"
bash tools/test_ensayo_usb_rates.sh
bash tools/test_usb_rapido.sh
```

El ensayo requiere Hytsidrop USB activo, ocioso y en 149/HT40+, una sola RTL8821CU y el kernel exacto. Acepta tanto el binario instalado como el montaje temporal anterior de 99-ht-check.conf. El modo sin montaje se comprobó con pruebas de restauración simulada tras reiniciar. Las mediciones físicas se hicieron con el montaje anterior. Usar artefactos de confianza en una ventana de mantenimiento. El siguiente comando solo comprueba el entorno.

```bash
sudo bash tools/ensayo_usb_rates.sh check "$ko" "$UID" 600 --release
```

Para el ensayo con retirada anticipada, se usa una unidad transitoria con copia de restauración local. Omitir `--release` tanto en la comprobación como en la ejecución para el control. El comando no inicia envíos.

```bash
sudo systemd-run --unit=hytsidrop-usb-rates --collect --service-type=exec \
  --expand-environment=no -p RuntimeMaxSec=720 -p TimeoutStopSec=infinity \
  -p 'ExecStopPost=/usr/bin/bash /run/hytsidrop-usb-rates/rollback.sh restore-auto' \
  /usr/bin/bash "$PWD/tools/ensayo_usb_rates.sh" run "$ko" "$UID" 600 --release
```

El selector arranca en modo adaptativo y la MTU de mon0 se ajusta temporalmente a 3900. Se puede consultar `/sys/module/rtw88_usb/parameters/awdl_stats` durante la ventana. `sudo systemctl stop hytsidrop-usb-rates` solicita el cierre anticipado. La restauración espera a que terminen las conexiones AWDL y puede prolongarse si un socket queda abierto. Comprobar en `journalctl -u hytsidrop-usb-rates` que terminó la restauración, que el servicio USB está activo y que se recuperaron la MTU y el montaje previos. No editar el script durante la ejecución.

## Ventana de reintento para pares HT40

El 26 de diciembre de 2026 a las 12:50 (Bogotá), el control con retención por dos reintentos completó 61 227 027 bytes originales en 14,908 s con HTTP 200 en el iPhone 14 estándar. El caudal de archivo fue de 4,107 MB/s. Filin aceptó directamente 14 383 pares y conservó otros 9 981 tras EAGAIN. De estos últimos, recuperó 5 468, abandonó 30 por cambio de secuencia y agotó el margen de reintentos en 4 483. Abandonar un par devuelve los originales al envío individual en orden. El contador no mide pérdidas por radio.

El experimento permite que el socket libere al menos un hueco para el par. Antes, procesar tráfico de recepción podía provocar dos intentos casi consecutivos. Ahora el primer EAGAIN abre un plazo monotónico de 2 ms. El bucle de eventos sigue atendiendo los anuncios y la recepción. Prueba a los 100 µs, después a intervalos de 200 y 400 µs, con un último intento al vencer el plazo. Un primer aviso POLLOUT puede adelantar la prueba. Si el socket continúa lleno, vuelve al temporizador para evitar un bucle de avisos. La planificación del sistema puede retrasar el despertar.

Cada envío vuelve a consultar la disponibilidad AWDL. Cuando el par de dispositivos pierde esa disponibilidad, filin desarma el temporizador hasta que pueda volver a intentarlo. Si cambia la secuencia, recupera la trama original sin reutilizar el número. Solo consume el segundo segmento después de aceptar el par. Este modo requiere HT40 adaptativo promovido en 149, single-ack y retención de pares estándar. Quedan fuera BA, AP externo, burst, data-socket y las tramas de retorno del receptor.

### Prueba local

Desde la raíz del proyecto, con namespaces de usuario disponibles, se pueden reproducir tres series sin usar radios ni archivos del usuario.

```bash
cargo test --locked --offline -p filin-rs modeled_pair_retention -- --nocapture
bash tools/bench_filin_queue.sh --window
bash tools/bench_filin_queue.sh --window-slow
bash tools/bench_filin_queue.sh --window-rx
```

Cada serie veth alterna control, ventana, ventana y control. Cada pasada verifica los 8 192 segmentos de 1 378 bytes útiles en orden y compara su contenido completo. La cola del emisor tiene 64 KiB efectivos. El monitor en silencio simula un despertar de mantenimiento a los 4 ms. El tercer escenario añade tráfico sintético de vuelta desde otra hebra con esperas de 200 µs. El modelo separado usa tiempos de servicio supuestos y comprueba también cambios de secuencia y pausas de disponibilidad.

| Primera serie veth | Control, MB/s | Ventana, MB/s | Pares en control | Pares con ventana |
|---|---|---|---|---|
| 120 Mbit/s | 11,612 y 11,647 | 13,651 y 13,730 | 4096 y 4096 | 4096 y 4096 |
| 32 Mbit/s | 3,675 y 3,681 | 3,677 y 3,681 | 4096 y 4096 | 4096 y 4096 |
| 32 Mbit/s con retorno | 3,645 y 3,666 | 3,675 y 3,670 | 2358 y 2246 | 4096 y 4096 |

Al repetir la serie de 32 Mbit/s con retorno, el control agrupó 2 119 y 2 308 pares y la ventana volvió a agrupar 4 096 en ambas pasadas. Las tres series y sus repeticiones terminaron con cero descartes de la cola virtual. A 120 Mbit/s se reducen esperas del emisor. A 32 Mbit/s con retorno se agrupan más segmentos y apenas varía el caudal. El limitador virtual cobra principalmente por byte. La prueba omite contención de radio, ACK de enlace, firmware USB y respuestas de iOS. Los resultados no acreditan 10 MB/s en AirDrop.

### Activación y vuelta al control

En este host, el despliegue de la rama experimental se realizó con USB rápida activa y en reposo, single-ack activo y retain-pair vacío. El [despliegue](../tools/deploy-filin-pair-baseline.sh) comprueba las dos huellas concretas de esta compilación, protege el reinicio de la USB y verifica la ruta de wlo1 y el proceso nuevo. El respaldo local es `filin.before-pair-window`. Una compilación distinta requiere revisar las huellas antes de desplegar.

```bash
# Una sola vez, desde el binario de referencia y con la USB en reposo
sudo bash tools/deploy-filin-pair-baseline.sh deploy-window

# Alternar por separado, entre cargas, en la misma sesión
sudo bash tools/filin-pair-profile.sh window-off
sudo bash tools/filin-pair-profile.sh window-on

# Recuperar el binario original y la retención de dos reintentos
sudo bash tools/deploy-filin-pair-baseline.sh restore-window
```

Los selectores de /run se pierden al reiniciar la USB. Con el binario nuevo y una sesión rápida recién iniciada, usar `baseline`, luego `retain-on` y finalmente `window-on` en el [selector de perfil](../tools/filin-pair-profile.sh). El contenido exacto `window` seguido de salto de línea solicita la variante. El marcador vacío selecciona el control.

Comprobar en el journal el cambio de `AWDL adaptive pair window` antes del siguiente envío manual. En `AWDL adaptive pair totals`, `windowed` cuenta pares retenidos bajo la política nueva, `late_recovered` cuenta aceptaciones después de al menos dos reintentos bloqueados consecutivos y `writable_wakes` cuenta avisos de escritura. Comparar `exhausted / held`, retransmisiones TCP, bytes confirmados el primer segundo y bytes originales divididos por el tiempo hasta HTTP 200. Mantener el mismo teléfono, archivo y posición. Medir también el sentido inverso antes de integrar la rama.

### Resultado real y activación por evento

A las 13:47 del 26 de diciembre, la variante de 2 ms terminó 61 227 027 bytes en 12,551 s con HTTP 200 (4,878 MB/s). Recuperó 10 519 de 11 192 pares retenidos, con 425 agotados y 248 cambios de secuencia. En el primer segundo TCP confirmó 3,18 MB y entre los segundos 2 y 12 promedió 5,16 MB/s. Es una pasada del iPhone 14 estándar. El journal muestra una demora de 50,7 ms entre la solicitud de HT40 y su aplicación.

El cambio siguiente añade inotify al archivo del selector. Si coinciden un cambio de puerto y datos en TAP, filin lee primero el puerto nuevo. Sigue consultando el selector cada 100 ms como respaldo. Ocho activaciones locales con un puerto reservado sin conexión dieron de 0,205 a 0,399 ms desde la escritura hasta el registro de filin (mediana 0,339 ms). Esto prueba la señalización en reposo. Falta medir el primer segundo de una carga real con esta versión.

Para esta compilación, `sudo bash tools/deploy-filin-pair-baseline.sh deploy-start` instala la variante desde la versión de ventana de 2 ms. `sudo bash tools/deploy-filin-pair-baseline.sh restore-start` restaura la compilación previa. Ambos comprueban las huellas fijadas y reinician la USB solo en reposo. La línea de aplicación incluye `notified=true` si el cambio llegó por inotify.
