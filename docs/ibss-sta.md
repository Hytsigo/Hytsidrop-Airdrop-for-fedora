# Alta experimental de un par HT/WMM en IBSS

Linux 7.3.4 no permite `NL80211_CMD_NEW_STATION` para `NL80211_IFTYPE_ADHOC`: `net/wireless/nl80211.c::nl80211_new_station()` devuelve `EOPNOTSUPP` en el `switch` de tipos. Sin `STA_LISTEN_INTERVAL`, tasas y `STA_AID`/`PEER_AID` la petición falla antes con `EINVAL`. `DEL_IBSS_STA` habilita el borrado, no el alta. Verificado en el tarball local del RPM fuente de Fedora. No usar AID inventados, modo AP ni TDLS para intentar entrar por esa ruta.

El [parche incremental](../patches/mac80211-sta-ibss-ht-wmm.patch) añade un punto de entrada privado a `mac80211` sobre el [parche TX BA](mac80211-ba.md). Requiere `CONFIG_MAC80211_DEBUGFS`, debugfs accesible y el parámetro de módulo de solo lectura `ibss_sta_register=1` (desactivado por defecto, independiente de `ibss_tx_ba`). Expone `phyN/netdev:<ifname>/ibss_sta_register` con modo `0200` solo en IBSS; cada escritura exige `CAP_NET_ADMIN`. No cambia cfg80211/ABI nl80211. Requiere una IBSS abierta, activa y ya unida con BSSID fijo y canal primario HT20/HT40 de 2,4/5 GHz coincidente con la evidencia. Para ensayar BA se configura también la tupla `ibss_tx_ba` para ese mismo par y el TID correspondiente.

## Evidencia y preparación sin efectos

Usar una lista de IEs capturada del **mismo transmisor y canal**, reciente y con procedencia verificable. `--peer` es la MAC transmisora de esa captura (la RA de Linux al transmitir), no el BSSID alternativo. `--cell-bssid` es el BSSID fijo de la IBSS **local**; `--frequency` es la frecuencia **primaria**, no el centro de HT40. Conservar los IEs completos con ID y longitud: Supported Rates (1), Extended Supported Rates (50, si existe), HT Capabilities (45, 26 bytes) y WMM Information o Parameter v1 (221, `00:50:f2:02`). No sintetizar tasas, HT ni WMM a partir del PHY local, de una tasa observada, de tráfico QoS o de banderas AWDL no equivalentes. Si filin no observa los IEs requeridos de ese par, detener el ensayo en este punto.

```bash
python3 tools/ibss_sta.py --phy "$PHY" --interface awdlibss0 \
  --cell-bssid "$CELL_BSSID" --peer "$CAPTURED_SA" \
  --frequency "$CAPTURED_PRIMARY_MHZ" --ies-hex "$CAPTURED_IES_HEX"
```

El modo por defecto no abre debugfs ni consulta la red: muestra la ruta y el mensaje binario v1. El formato privado es `version:u8, cell:6, peer:6, MHz:be16, HT:26, n_rates:u8, n_wmm:u8, rates:n_rates, WMM:n_wmm`. Solo en una sesión de laboratorio autorizada, con el módulo experimental ya activo y las precondiciones verificadas, `--apply` hace una única escritura sin reintentos. La herramienta valida sintaxis y estructura; no autentica la identidad ni verifica por sí sola la procedencia de esos bytes.

## Comportamiento en el kernel y verificación futura

El kernel vuelve a validar los datos y el estado de la interfaz bajo el bloqueo del wiphy. Comprueba compatibilidad de tasas (incluidas todas las básicas de la celda), colas QoS y un conjunto MCS HT común no vacío en 0–31. Usa solo las tasas aportadas y únicamente traduce WMM a `sta.wme`, sin habilitar U-APSD. Inicializa control de tasa y ejecuta las transiciones normales de una IBSS abierta antes de publicar la estación. Un rechazo del driver se propaga como error en vez de conservar una estación solo software. No reemplaza una estación existente; rigen los límites, la caducidad y la salida normal de IBSS.

En una prueba posterior, verificar el par con `iw dev awdlibss0 station get <peer>` (autorización y WMM) y las capacidades HT efectivas en debugfs. La presencia del par no acredita negociación BA ni tráfico A-MPDU: se necesita el flujo QoS de la TXQ elegida, más captura ADDBA y Block Ack, como describe [el experimento BA](mac80211-ba.md).

## Validación offline

- Base: tarball Linux 7.3.4 del RPM fuente local. Aplicar primero `patches/mac80211-ibss-awdl-tx-ba.patch` y luego `patches/mac80211-sta-ibss-ht-wmm.patch`, desde la raíz del árbol de fuentes.
- Compilar con `make -C <kernel-devel-7.3.4-100.fc43.x86_64> M=<árbol>/net/mac80211 -j8 modules`. Módulo experimental y log en `target/diagnostico/ba-experiment/sta-replay/net/mac80211/mac80211.ko` y `target/diagnostico/ba-experiment/sta-build.log`. BTF se omite si falta `vmlinux`.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools -p test_ibss_sta.py -v`. Fixtures sintéticas solo para probar el formato; la escritura se simula.
- Sin `sudo`, cambios de red, carga de módulos ni alta real durante la validación. Las pruebas de kernel compiladas no se ejecutaron.
