# Alta experimental IBSS con evidencia compacta AWDL (v2)

Aplicar [el parche compacto](../patches/mac80211-awdl-compact.patch) después de `mac80211-ibss-awdl-tx-ba.patch` y `mac80211-sta-ibss-ht-wmm.patch`. Usa el mismo archivo privado `phyN/netdev:<ifname>/ibss_sta_register` de [v1](ibss-sta.md), con `CONFIG_MAC80211_DEBUGFS`, el parámetro `ibss_sta_register=1` (desactivado por defecto), modo `0200` y `CAP_NET_ADMIN`. V1 sigue aceptando su formato original. No hay un ABI nl80211 nuevo.

## Mensaje binario v2

Una única escritura en offset 0; longitud exacta, sin terminador. La frecuencia es la del canal **primario**, no la del centro de HT40.

| Offset | Campo | Valor |
| ---: | --- | --- |
| 0 | `u8` versión | `2` |
| 1 | 6 bytes | BSSID fijo de la celda IBSS local |
| 7 | 6 bytes | MAC transmisora del par; no su BSSID alternativo |
| 13 | `be16` MHz | `5745` (`16 71`, canal 149) |
| 15 | `u8` longitud TLV7 | 8–11 |
| 16 | `u8` número de tasas | 1–8 |
| 17 | `u8` flags | Exactamente `0x03`: bit 0 = QoS unicast observado; bit 1 = ADDBA Request observado |
| 18 | valor TLV7 | Cuerpo crudo, sin tipo ni longitud |
| 18 + longitud TLV7 | tasas legacy | OFDM en unidades de 500 kb/s: `12, 18, 24, 36, 48, 72, 96, 108` (decimal), sin duplicados ni bit de tasa básica |

Las tasas deben estar confirmadas para ese mismo par y canal. El kernel comprueba que la radio admita cada una y que el conjunto cubra todas las tasas básicas de la celda; no añade tasas por defecto. Los dos flags describen observaciones recientes del mismo transmisor a 5745 MHz. El kernel valida el mensaje y el estado local, pero no puede autenticar la captura ni inferir la vigencia o identidad del par a partir de esos bytes.

## Límites del perfil

- Requiere una IBSS abierta, activa y unida, con BSSID fijo y primario 5745 MHz en banda de 5 GHz, HT20 o HT40, colas QoS y soporte de alta de estación en el driver. En HT40, el par y la radio local deben admitir 40 MHz y el par no debe anunciar intolerancia a 40 MHz. El TLV no acredita que el par esté usando el canal secundario de la celda.
- Del TLV7 se usan el ancho anunciado (palabra LE16 en offset 2), los parámetros A-MPDU (offset 4; se rechazan bits reservados) y solo el primer octeto de la máscara RX MCS (offset 5). Se intersecta con la capacidad HT local efectiva. La intersección debe ser no vacía y se limita a un flujo, MCS 0–7. Se ignoran el prefijo, el sufijo, los octetos MCS de flujos adicionales y los demás bits de capacidad HT.
- Muestra del **iPhone 14 normal**: `00 00 6f 00 1f ff ff 00 00`. El perfil resultante solo considera HT40 si la celda y la radio lo permiten, A-MPDU factor 3/densidad 7, y MCS 0–7 antes de la intersección local. El segundo `ff` no habilita un segundo flujo. El TLV por sí solo no aporta tasas legacy ni completa el mensaje v2.
- Se activa `sta.wme` a partir de ambas observaciones. El perfil no genera un IE WMM ni un HT IE estándar, y no añade U-APSD, SGI, capacidades TX MCS ni VHT/HE/EHT. Las balizas no amplían el perfil v2; el par caduca por las reglas normales de IBSS y se descarta al completar un cambio de canal. El alta no reemplaza estaciones existentes y propaga un rechazo del driver.
- El alta no negocia BA automáticamente ni acredita tráfico agregado. El parámetro `ibss_tx_ba`, si se usa, sigue siendo independiente; la negociación y el A-MPDU deben comprobarse en la captura, no a partir de `sta.wme` o de la presencia del par.

## Verificación offline

Base local Linux 7.3.4; `kernel-devel` Fedora `7.3.4-100.fc43.x86_64`. Aplicar los tres parches en el orden indicado y compilar con `make -C <kernel-devel> M=<árbol>/net/mac80211 -j8 modules`. El artefacto queda en `target/diagnostico/ba-experiment/compact-replay/net/mac80211/mac80211.ko` y el log en `target/diagnostico/ba-experiment/compact-build.log`. BTF se omite si falta `vmlinux`. Verificación sin sudo, red, carga de módulos ni escrituras en debugfs; queda pendiente el ensayo con el par real.

## iPhone 14 estándar y prueba del 25 de diciembre

El dispositivo activo fue el **iPhone 14 estándar**. El iPhone 8 y el 14 Pro Max son dispositivos distintos y no participaron en esta medición. La herramienta [awdl_compacto.py](../tools/awdl_compacto.py) exige seleccionar explícitamente el modelo para el informe. Esa etiqueta no determina las capacidades de radio.

Durante el descubrimiento del 14 estándar se filtró por transmisor y BSSID AWDL en mon0. La comprobación encontró en memoria un MIF con TLV 7 de 9 bytes, QoS unicast dirigido al PC y una petición ADDBA inmediata del mismo par. Se construyeron 30 bytes v2 en simulación con las tres tasas obligatorias. No hubo IE de tasas. La simulación no escribe en el kernel y no acredita la recepción de ninguna tasa por el iPhone. No se guardaron paquetes. No se transfirió un archivo.

## Solicitud sin IE de tasas y vinculación posterior al arranque

Aplicar después de v2 [el mínimo de 5 GHz](../patches/mac80211-awdl-minimum.patch) y [la vinculación única](../patches/mac80211-awdl-bind-once.patch). El módulo combinado de laboratorio queda en `target/diagnostico/ba-experiment/minimum/net/mac80211/mac80211.ko`. No sustituir el módulo instalado. La compilación no ejecuta las pruebas del kernel.

- Sin opciones de escritura, el lector de pcap radiotap solo simula. `--simular-obligatorias` permite reproducir el ensayo v2 y es incompatible con `--apply`. Las tasas explícitas se conservan.
- `--minimo-kernel` solo selecciona v3 cuando faltan las tasas. La cabecera v3 tiene 18 bytes, versión 3, longitud de tasas cero y ningún octeto de tasas añadido. Con la muestra de 9 bytes se transmiten 27 bytes al kernel. Este calcula `ieee80211_mandatory_rates(sband)`, como la ruta nativa de IBSS, y exige que cubra todas las básicas de la celda. Es una hipótesis de compatibilidad con el mínimo obligatorio del estándar. Si la celda no tiene básicas o exige más, se rechaza. Una lista explícita siempre usa v2, sin ampliación.
- Solo `--apply` permite escribir. Requiere un flujo en vivo de origen confiable, reloj local, dirección del par y USB verificadas. Los tiempos máximos son 2 s para MIF y 15 s para QoS y ADDBA. El filtro exige 5745 MHz. Una captura o una MAC no autentican al propietario del teléfono.
- `--vincular` junto con `--apply` permite escribir una vez el parámetro vacío tras la enumeración de la USB. El módulo combinado limita la vinculación a awdlibss0, TID 3 y BSSID AWDL, con PHY y par exactos. Si el alta falla, la vinculación permanece hasta descargar el módulo. No se puede reutilizar para otra identidad.
- Con `HYTSIDROP_TX_BA=1`, filin permite el descubrimiento mientras espera. Solo selecciona QoS al observar la vinculación exacta y las marcas IBSS_AWDL, IBSS_EXPLICIT, INSERTED y AUTHORIZED sin BLOCK_BA en debugfs. Revalida en cada refresco de estado. Una estación caducada deja de habilitar esa ruta.

El siguiente ensayo requiere una ventana de mantenimiento porque mac80211 se comparte con la radio interna. Primero verificar la restauración local de ambos controladores y la ruta por wlo1. Después del alta hacen falta negociación iniciada por Linux, TX_OPERATIONAL, confirmación de secuencias por Block Ack y un envío con HTTP 200. No atribuir una mejora de velocidad a la mera construcción del mensaje.

## Ensayo físico temporal: PC → iPhone 14 estándar

Para repetir el ensayo del 25 de diciembre, usar el [procedimiento instrumentado](ba-tx-resultado.md#siguiente-ensayo): `ensayo_ba.sh` ahora espera el módulo `observe`, no el artefacto original `minimum`.

Desde una terminal **local**, sin transferencias en curso y con los otros equipos Apple fuera de descubrimiento al anclar el certificado, seguir los comandos de la guía instrumentada. `wlo1` y la USB se reenumerarán: no depender de SSH para restaurarlas. `tools/ensayo_ba.sh check` se puede ejecutar antes con `bash`, sin privilegios. Si quedó una unidad anterior en `failed`, confirmar primero la restauración antes de `systemctl reset-failed`; la nueva unidad se lanza con `--collect`.

1. Seguir `journalctl -fu hytsidrop-ensayo-ba.service`. Cuando el script abra la ventana, abrir AirDrop en el **iPhone 14 estándar** y ejecutar `verificar` como usuario local. La captura en RAM filtra por la MAC actual del vecino IPv6 verificado por TLS en `awdl0`, BSSID AWDL y tramas de acción/QoS. El registro vuelve a validar la frecuencia de radiotap y exige MIF, QoS y ADDBA entrante recientes. Si falta evidencia, el ensayo termina y restaura; no forzar el alta desde un pcap antiguo. Si falla el alta, esperar el rollback completo antes de un nuevo ensayo: la vinculación puede haber quedado escrita hasta descargar el módulo.
2. Solo tras `ALTA OK`, enviar al iPhone una muestra desechable (p. ej. `dd if=/dev/urandom of=/tmp/hytsidrop-ba-muestra.bin bs=1M count=4 status=none`) con el flujo habitual de Hytsidrop. Verificar aceptación, HTTP 200 de `/Upload` y recepción completa. No enviar archivos personales ni iniciar un segundo envío al vencer la ventana de tres minutos.
3. Para acreditar BA **de salida**, correlacionar `mac80211:api_start_tx_ba_session` y `mac80211:drv_ampdu_action` (`TX_OPERATIONAL` para TID 3, par correcto) si hay trazas, y una captura pasiva independiente en canal 149: ADDBA Request del PC, respuesta concordante del iPhone y Block Ack cuyo bitmap reconozca las secuencias de las MPDU transmitidas. El filtro de alta no mide esa negociación. Si no hay segunda radio o no se ven esos metadatos, calificar BA por aire como no verificado. Consultar [ampdu-driver.md](ampdu-driver.md) para los criterios.

**Restauración:** `ExecStopPost` corre localmente al terminar, fallar, vencer el límite o ejecutar `sudo systemctl stop hytsidrop-ensayo-ba.service`. Antes de parar el USB espera a que desaparezcan los sockets activos de AWDL; por eso la restauración puede superar el plazo del ensayo. No forzar la parada ni iniciar nuevos envíos durante la espera. Comprobar `Restauración terminada` en el journal, `systemctl is-active hytsidrop@usb.service`, `ip -4 route get 1.1.1.1` por `wlo1`, y `systemctl show hytsidrop@usb.service -p BindReadOnlyPaths` volviendo a `/run/hytsidrop-ht-check`. Verificar también que desaparecieron `ibss_sta_register` e `ibss_tx_ba` de `/sys/module/mac80211/parameters/`.

Si el journal informa **restauración incompleta**, cuando finalice la unidad y no haya transferencias, reintentar localmente con `sudo /usr/bin/bash /run/hytsidrop-ensayo-ba/rollback.sh restore`. Se conservan el estado de restauración en `/run` y el drop-in `99-ht-check.conf` original. Si el kernel se bloquea, el rollback en espacio de usuario no puede ejecutarse; un reinicio recupera el módulo instalado, pero no conserva ningún drop-in de `/run`.
