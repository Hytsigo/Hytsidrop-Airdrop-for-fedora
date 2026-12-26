# Revisión de selección segura del iPhone 14 estándar

Revisión offline del flujo que elige el par para el ensayo BA y del anclaje TLS previo a la recarga USB. No se modificó código de Sol, no se usó `sudo`, no se cambió la red y no se ejecutó ningún envío ni handshake TLS real.

**Seguimiento:** las observaciones de abajo describen el código revisado originalmente. El [procedimiento actualizado](ba-tx-resultado.md) documenta la segunda comprobación antes del registro y el envío de la muestra fijada. Sigue pendiente observar en vivo la estabilidad del DER y confirmar de forma manual el modelo; los endpoints múltiples se siguen rechazando.

## Dictamen y bloqueos

El flujo actual falla cerrado ante la mayoría de ambigüedades: no conserva una MAC anterior, exige una coincidencia única del pin, comprueba el certificado en la IPv6 exacta y pide un MIF reciente de esa MAC en 5745 MHz. Aun así, **no permite presentar la selección como «iPhone 14 estándar verificado» sin cerrar estos puntos**:

1. **Estabilidad del certificado completo no demostrada.** `par_ensayo_ba.py` ancla el SHA-256 del DER antes de recargar la USB y vuelve a exigir el mismo DER después. No hay evidencia en el repositorio de que iOS conserve ese certificado al cerrar/abrir AirDrop o al desaparecer y reaparecer la interfaz AWDL. Si cambia, el flujo rechaza correctamente, pero el ensayo no puede continuar; no se debe sustituir el pin por nombre ni por `CERT_NONE`.
2. **«iPhone 14 estándar» no se identifica automáticamente.** El anclaje filtra por el nombre visible que escribe el usuario (`par_ensayo_ba.py:45-55`); después solo se comprueba canal, frecuencia, frescura y forma del TLV HT (`:85-101`). Además, `ensayo_ba.sh:224` pasa siempre `--modelo 14`. El perfil HT es evidencia de capacidades, no una prueba de modelo (`docs/ibss-compact-kernel.md:27,:37`). Si se ancla el nombre de un 14 Pro Max o de otro equipo, el flujo lo acepta como «14».
3. **Queda un TOCTOU entre el pin TLS y el alta.** `verify()` devuelve la MAC después de comprobar certificado, vecino y MIF (`par_ensayo_ba.py:121-132`). Después, `register_live()` filtra la captura solo por esa MAC y BSSID AWDL (`ensayo_ba.sh:216-224`); el pin no vuelve a comprobarse durante la captura ni el alta. Un cambio de asociación IPv6/MAC o una suplantación de MAC en esa ventana no queda cubierto criptográficamente por el certificado.
4. **Un mismo iPhone con dos endpoints se rechaza.** `send.find()` solo deduplica por dirección (`desktop/send.py:177-191`) y `discovered()` exige un único par `(endpoint, fingerprint)` (`par_ensayo_ba.py:45-55`). Si el iPhone responde por su IPv6 de privacidad anunciada por mDNS y también por la EUI-64 derivada de `/peers`, hay dos endpoints con el mismo certificado y el anclaje/`verificar` aborta. Es un falso negativo operativo.
5. **`current_channel` no es un dato por par.** `fresh_mif()` exige `current_channel == 149` (`par_ensayo_ba.py:90`), pero `/peers` expone el canal global de filin (`crates/filin-rs/src/lib.rs:8999-9019`). La prueba por par es `station_mif.frequency_mhz == 5745`; el canal global añade un rechazo posible durante un salto, no una prueba adicional de que el peer esté en 149.
6. **No hay pruebas automatizadas del helper.** No existe un `test_par_ensayo_ba.py`; las suites actuales cubren `awdl_compacto.py` y la carga de `send.py`, no la selección, el buzón ni la carrera vecino/TLS. En esta revisión se probaron funciones puras con un script temporal, sin añadir archivos.

## Flujo revisado

1. **Anclaje, como usuario local.** `par_ensayo_ba.py anclar NOMBRE` llama a `send.find()`, que descubre endpoints por mDNS y `/peers`, abre TLS y consulta `/Discover` en todos los candidatos (`desktop/send.py:177-191`). `discovered()` se queda con las etiquetas iguales al nombre, exige un único endpoint+DER y devuelve el SHA-256 del DER (`par_ensayo_ba.py:45-55,222-223`). El certificado se obtiene con `CERT_NONE` y solo se autentica por ese pin (`:104-113`).
2. **Ventana de selección, en la unidad root.** `ensayo_ba.sh` pasa UID no root y pin a `par_ensayo_ba.py escuchar`. El buzón es un socket abstracto por `InvocationID`; solo acepta conexiones con el UID exacto (`:146-183`). El helper local `verificar` redescubre por pin y envía IPv6/puerto (`:195-207`). Root resuelve el vecino unicast IPv6→MAC, hace un handshake TLS en esa IPv6 y comprueba el pin, exige `fresh_mif()` para la MAC, y vuelve a leer la asociación IPv6/MAC (`:121-132`). La MAC no se reutiliza de una ejecución previa.
3. **Captura y alta.** Con la MAC devuelta, `register_live()` captura en `mon0` tramas con `addr2 == peer`, `addr3 == BSSID AWDL` y acción/QoS (`ensayo_ba.sh:216-224`). `awdl_compacto.py` exige MIF de menos de 2 s, QoS y ADDBA de menos de 15 s, frecuencia 5745 y escribe el alta vinculando PHY, `awdlibss0`, peer, TID 3 y BSSID (`tools/awdl_compacto.py:93-105,146-158`). Solo entonces se imprime `ALTA OK`.
4. **Envío normal.** El envío de Hytsidrop no consume este pin: vuelve a descubrir y compara el DER entre descubrimiento y conexión (`desktop/send.py:374-375`). Sigue sin verificar identidad Apple ni hostname (`README.md:11`); el pin del ensayo es una comprobación adicional del experimento, no una autenticación de AirDrop.

## Hallazgos

- **Frescura y expiración.** `/peers` conserva peers hasta 15 s (`crates/filin-rs/src/lib.rs:3619-3633`), pero la selección exige `last_seen_ms_ago` y `station_mif_age_ms` estrictamente menores que 2000 ms (`par_ensayo_ba.py:85-93`). Los límites 1999/2000 se comportan como se espera; el MIF es evidencia de acción reciente con BSSID AWDL y origen unicast (`crates/filin-rs/src/lib.rs:7140-7145`).
- **Vecino.** Se aceptan estados `PERMANENT`, `REACHABLE`, `STALE`, `DELAY` y `PROBE` (`par_ensayo_ba.py:69-75`). AWDL instala entradas `NUD_PERMANENT` (`crates/filin-rs/src/lib.rs:10908-10909`); aceptar `STALE`/`PROBE` no aporta frescura y conviene restringirlo o justificarlo. La búsqueda exige una sola fila y rechaza MAC multicast, local, cero, BSSID y la MAC local (`:58-76`).
- **Aprendizaje del vecino.** filin deriva la EUI-64 de la MAC y aprende IPv6 de privacidad desde tramas IPv6 desencapsuladas (`crates/filin-rs/src/lib.rs:5159-5167,7233-7240`). El handshake TLS a la IPv6 concreta compensa en gran parte esa confianza débil, pero el mapeo no está autenticado por sí mismo; la relectura de `verify()` reduce la carrera, no la elimina después de devolver la MAC.
- **Duplicados.** La UI bloquea dos destinatarios con el mismo nombre (`desktop/hytsidrop.py:469-474`), pero el helper de ensayo tiene su propia regla: dos nombres iguales con certificados distintos abortan; el mismo certificado en dos endpoints también aborta. El primer caso es deseable; el segundo puede impedir seleccionar un único iPhone.
- **Anclaje no pasivo.** `send.find()` consulta `/Discover` en todos los endpoints visibles, no solo en el nombre elegido. No envía archivos, pero conviene hacerlo con los otros equipos fuera de descubrimiento, como ya indica `docs/ba-tx-resultado.md:33`.
- **Vinculación de identidad.** `verify()` comprueba el pin antes de la captura y `awdl_compacto.py` comprueba la MAC/BSSID/MIF después; no hay un token o comprobación TLS que acompañe a la captura. Para el objetivo del ensayo es una garantía razonable si el entorno está aislado, pero debe declararse como límite y no como autenticación fuerte del propietario.
- **Cobertura offline ausente.** Las pruebas actuales de `awdl_compacto` cubren TTL, tasas y vinculación; las de `send` cubren carga y confirmación. No cubren `discovered()`, `valid_mac()`, `neighbor_mac()`, `fresh_mif()`, el buzón UID ni la ventana de 120 s.

## Matriz de pruebas

### Offline (sin red, sin root, sin tocar el hardware)

| ID | Caso | Resultado esperado | Estado en esta revisión |
|---|---|---|---|
| O1 | `PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s desktop -p 'test_*.py' -v` | Suite de envío/carga sin regresiones | 9 pruebas OK |
| O2 | `PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tools -p 'test_*.py' -v` | Suite de validación AWDL sin regresiones | 63 pruebas OK |
| O3 | `bash -n tools/ensayo_ba.sh` y parseo AST de `par_ensayo_ba.py` | Sintaxis válida | OK |
| O4 | `endpoint()` con IPv6 link-local `%awdl0`, `%eth0` y global | Acepta solo link-local en `awdl0` | OK; rechaza `%eth0` y global |
| O5 | `valid_mac()` con MAC unicast, multicast, local, cero y BSSID AWDL | Acepta solo la unicast no reservada | OK |
| O6 | `discovered()` con un nombre único; dos nombres iguales con DER distinto; mismo DER en dos endpoints (por nombre y por pin) | Único: devuelve `(endpoint, sha256)`; ambiguos: abortan | OK; los tres ambiguos abortan. El último es el falso negativo H4 |
| O7 | `fresh_mif()` con edades 1999/2000 ms, canal 44, frecuencia 5220, HT corto y MAC duplicada | Acepta solo el caso 1999 ms a 149/5745 y HT válido | OK; 1999 acepta, 2000 y los demás rechazan |
| O8 | Pruebas unitarias propuestas para `par_ensayo_ba.py`: pin inválido, nombre ausente, vecino inexistente/duplicado, `STALE`, cambio de vecino durante `verify`, UID incorrecto, ventana agotada, payload >256 B | Todo lo ambiguo o vencido aborta; solo el caso único y fresco continúa | **Pendiente**; no hay archivo de pruebas en el repo |
| O9 | Prueba de `send.find()` con el mismo DER en dos endpoints | Debe documentarse si se colapsa por certificado o se rechaza | **Pendiente**; el código actual no deduplica por DER |
| O10 | Prueba con `current_channel` global distinto de 149 y `station_mif.frequency_mhz == 5745` | Decidir si se rechaza por seguridad o se acepta por evidencia por par | **Pendiente**; hoy rechaza por el canal global |

### En vivo (solo operador autorizado, en ventana de mantenimiento)

No ejecutar estas pruebas desde esta revisión. No envían archivos; el handshake TLS y `/Discover` sí contactan al teléfono. Registrar solo hashes, tiempos y resultados, no nombres personales ni MAC completas.

| ID | Paso | Criterio de observación |
|---|---|---|
| L1 | Con AirDrop abierto, repetir `/Discover` tres veces en la misma sesión | Comparar SHA-256 del DER; anotar si cambia. No asumir igualdad |
| L2 | Cerrar y volver a abrir la hoja AirDrop; repetir | El pin previo solo sirve si el DER es idéntico; si no, el flujo actual debe abortar |
| L3 | Bloquear/desbloquear el iPhone y alternar «Todos durante 10 minutos»; repetir | Registrar si el DER/SPKI cambia y en qué paso |
| L4 | Anclar antes; recargar la USB del PC; ejecutar `verificar` en la ventana de selección | Comparar el DER de antes y después de la recarga; es el caso que decide la viabilidad del pin previo |
| L5 | Reiniciar el iPhone y repetir | Registrar estabilidad; no relajar el pin para «hacerlo pasar» |
| L6 | Solo el iPhone 14 estándar visible, nombre confirmado por el usuario | `anclar` devuelve 64 hex; `verificar` obtiene `OK`; solo entonces esperar `ALTA OK` |
| L7 | Otro equipo con el mismo nombre visible | `anclar`/`verificar` deben abortar por coincidencia no única |
| L8 | Un solo iPhone que responda por dos IPv6 (mDNS y EUI-64) con el mismo DER | Observar el aborto actual de H4; decidir si se corrige el criterio de unicidad |
| L9 | El iPhone se aleja o cierra AirDrop durante la ventana | `verificar` debe fallar o agotar la ventana; no debe conservarse la MAC anterior |
| L10 | MIF con más de 2 s, canal 44/5745, frecuencia 5220 o TLV HT inválido | `fresh_mif()` y `awdl_compacto.py` deben rechazar; no forzar el alta |
| L11 | iPhone 14 Pro Max/8 visible o anclado por nombre | Comprobar que no se etiqueta como «14» sin confirmación humana; el perfil HT no basta para el modelo |
| L12 | El vecino IPv6 desaparece o cambia de MAC durante `verify` | Debe abortar por la relectura de `neighbor()` |
| L13 | La IPv6 responde con otro certificado o cambia el puerto | Debe abortar por pin distinto; no continuar con `CERT_NONE` |

### Protocolo de certificado

1. Para cada paso L1–L5, calcular `sha256(DER)` y, si se necesita distinguir una renovación con la misma clave, `sha256(SPKI)` con `openssl x509 -inform der ... -pubkey` y `openssl pkey -pubin -outform der`. No guardar el certificado completo ni datos del dispositivo.
2. Mantener el mismo pin solo si el DER completo coincide en los pasos que el flujo necesita, especialmente L4. Si el DER cambia pero el SPKI no, el pin actual es más estricto que la identidad de clave: no cambiarlo a nombre/`CERT_NONE`; decidir explícitamente si se rediseña el anclaje después de la recarga o si se usa SPKI con esa decisión documentada.
3. Si el DER cambia al cerrar/reabrir AirDrop o tras la recarga USB, **el anclaje previo a la recarga no es viable** y el flujo actual debe seguir abortando. No se debe considerar el nombre visible ni el perfil HT como sustituto del certificado.

## Criterios de aceptación para el ensayo

- El usuario confirma explícitamente nombre y modelo del iPhone antes de anclar; no se afirma que el flujo identifique automáticamente el «14 estándar».
- Hay un único endpoint con el pin y una única MAC IPv6→MAC; cualquier duplicado, nombre repetido, pin distinto, vecino ausente o MAC reservada aborta.
- El DER completo es estable en los pasos necesarios (al menos recarga USB y reapertura de AirDrop), o se rediseña el anclaje; no se relaja la autenticación.
- El MIF verificado pertenece a la misma MAC, es de menos de 2 s y tiene frecuencia 5745; el canal global 149 se trata como dato auxiliar, no como prueba por par.
- El vecino es actual y no cambia entre la primera lectura y la revalidación; se documenta el TOCTOU residual entre `verify()` y el alta mientras el pin no se compruebe también en la captura.
- Se añaden pruebas offline de `par_ensayo_ba.py` para todos los casos O8–O10 y pasan; las pruebas en vivo se registran sin datos personales.
- Solo después de `ALTA OK` se envía una muestra sintética desechable; nunca un archivo personal. La restauración de `wlo1`, USB y módulos se confirma antes de repetir.

## Referencias principales

- `desktop/send.py`: `candidates()` `:33-49`, TLS sin verificación `:91-96`, descubrimiento `:117-138`, `find()` `:177-191`, comparación de certificado antes de `/Ask` `:374-375`.
- `desktop/hytsidrop.py:469-474`: bloqueo de nombres duplicados en la UI; no sustituye al helper del ensayo.
- `tools/par_ensayo_ba.py`: `discovered()` `:45-55`, `valid_mac()`/`neighbor_mac()` `:58-82`, `fresh_mif()` `:85-101`, `tls_fingerprint()` `:104-113`, `verify()` `:121-132`, buzón `:146-183`, `submit()` `:195-207`.
- `tools/ensayo_ba.sh:207-237`: ventana de selección, captura filtrada por MAC y alta; `--modelo 14` fijo en `:224`.
- `tools/awdl_compacto.py:93-105,146-158`: TTL de evidencia, payload v2/v3 y vinculación de sesión.
- `crates/filin-rs/src/lib.rs`: timeout de peers `:3619-3633`, evidencia MIF `:7140-7145`, aprendizaje de vecinos `:5159-5167,7233-7240`, instalación `NUD_PERMANENT` `:6642-6672,10908-10909`, `build_peer_views()` `:9003-9019`.
- `crates/luftlift-rs/src/tls.rs:22-29,52-63`: certificado receptor efímero y verificador cliente permisivo.
- `docs/ibss-compact-kernel.md:21,27,37,47-48`: límites de autenticación del alta, perfil HT de muestra, modelo como etiqueta y vinculación.
- `docs/ba-tx-resultado.md:33`: procedimiento de anclaje y verificación descrito para el operador.
