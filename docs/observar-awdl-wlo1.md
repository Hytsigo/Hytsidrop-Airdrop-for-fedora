# Observador pasivo desde el PHY de `wlo1`

Herramienta optativa para obtener una segunda vista por aire del enlace AWDL de la USB durante el [ensayo HT40](ba-tx-resultado.md). Usa un monitor software temporal en el PHY de `wlo1` y no modifica `tools/ensayo_ba.sh` ni los parches.

## Requisitos y salvaguardas

- Se ejecuta como root (o con las capacidades necesarias para `iw` e `ip`) porque crea y retira un monitor temporal.
- Comprueba antes de crear nada que:
  - `wlo1` es `managed`, su ruta IPv4 sale por `wlo1` y está en `149 / 80 MHz / centro 5775 MHz`.
  - `awdlibss0` es `IBSS`, está en `149 / 40 MHz / centro 5755 MHz`, y comparte PHY y MAC con `mon0`.
  - El PHY de `wlo1` es distinto del PHY de la USB.
  - El monitor temporal `hytmonwlo1` no existe. Nunca toca una interfaz ajena con ese nombre.
  - La MAC del par es unicast, distinta de la local y de los BSSID AWDL/IBSS.
- Crea el monitor con `iw phy <phy-de-wlo1> interface add hytmonwlo1 type monitor flags control otherbss`; **no ejecuta ningún `set channel`**. El monitor hereda el canal del PHY de `wlo1`.
- Tras crearlo vuelve a verificar PHY, tipo, ruta y canales de `wlo1` y la USB. Lo retira en un `finally` también si falla la captura, si llega `SIGINT`/`SIGTERM` o si `timeout` termina la captura con código 124.
- La captura va por tubería a memoria: no escribe pcap, cargas ni direcciones. El filtro BPF y el analizador exigen el par local/par en ambos sentidos, los tipos acción/QoS/Block Ack y frecuencia 5745 MHz; acción y QoS exigen además el BSSID AWDL `00:25:00:ff:94:73`.
- La MAC del par se lee de un archivo o de stdin no interactivo y no se imprime. El proceso hijo `tcpdump` sí lleva las MAC en su filtro mientras dura la captura.

## Uso tras `ALTA OK`

En otra terminal local, desde la raíz del repositorio, después de confirmar **ALTA OK** y antes de que termine la ventana de envío:

```sh
sudo python3 -B tools/observar_awdl_wlo1.py \
  --peer-archivo /run/hytsidrop-ensayo-ba/trace-peer \
  --duracion 180
```

La duración por defecto es 180 s. El script imprime al final un único JSON por stdout; los diagnósticos de error van a stderr. Si el usuario que ejecuta puede leer `trace-peer` sin `sudo` completo, también se puede evitar la ruta como argumento con stdin no interactivo:

```sh
sudo bash -c 'python3 -B tools/observar_awdl_wlo1.py --peer-stdin --duracion 180 \
  < /run/hytsidrop-ensayo-ba/trace-peer'
```

Si se interrumpe con Ctrl-C, el proceso sale con código 130 y retira el monitor. Si quedara un `hytmonwlo1` por un `SIGKILL`, la siguiente ejecución se niega a continuar; comprobar primero que pertenece al PHY de `wlo1` y retirarlo solo en ese caso con `sudo iw dev hytmonwlo1 del`.

## Lectura del JSON

- `ventana`: duración solicitada y número de registros pcap recibidos.
- `verificacion`: nombres de PHY, ruta por `wlo1`, canales observados de `wlo1` y la USB, y retirada del monitor temporal.
- `tramas_enlace`: total de tramas del par aceptadas por el filtro, por dirección (`usb_tx`/`usb_rx`) y por tipo (`accion`, `datos_qos`, `block_ack`).
- `datos_qos`: total, `retry` (`no`, `si`, `pct`) y `ampdu_status` (`presente`/`desconocido`). `por_combinacion` agrupa por dirección, TID, tasa (`ht`/`vht`/`legacy`/`desconocida`), MCS, NSS, tasa legado, ancho, GI corto, Retry y presencia de `AMPDU_STATUS`.
- `block_ack`: si se observó alguna trama Block Ack, si se observó un acuse hacia la USB (`usb_rx`), el recuento bruto de tramas BA por dirección y el `intercambio_tid3` detallado de `TxBa`: `tx_qos`, `tx_ampdu_multi`, `rx_compressed_ba`, `rx_compressed_ba_qos_match`, `tx_ampdu_ba_match`, `tx_ampdu_ba_after_addba`, diálogo ADDBA/DELBA y contadores relacionados.

El recuento bruto de `tramas_ba` incluye cualquier Block Ack del par y no se limita a TID 3; el detalle de TID 3 está en `intercambio_tid3`.

## Límites de interpretación

- `AMPDU_STATUS` ausente en radiotap se informa como `desconocido`. **No** significa que la trama no formara parte de un A-MPDU.
- Un `tx_ampdu_multi` requiere al menos dos secuencias distintas bajo una misma referencia A-MPDU vista en radiotap. `tx_ampdu_ba_match` requiere además un Block Ack comprimido del par cuyo bitmap cubra al menos dos de esas secuencias; `tx_ampdu_ba_after_addba` exige además un diálogo ADDBA exitoso observado antes.
- `rx_compressed_ba_qos_match` es un recuento separado que **no exige `AMPDU_STATUS`**: cuenta Block Acks comprimidos del receptor (`peer -> USB`) del mismo par y TID cuyo bitmap cubre al menos dos secuencias QoS distintas del sentido USB→par realmente observadas en los 20 ms previos, resolviendo wrap de secuencia y sin contar duplicados. Confirma que se observaron esas dos secuencias QoS y el Block Ack que las cubre; **no** confirma pertenencia a un A-MPDU ni sustituye a `tx_ampdu_multi`/`tx_ampdu_ba_match`.
- No ver un Block Ack no demuestra que no exista. Los contadores son evidencia observable, no una tasa de éxito ni un recuento de pérdidas.
- MCS, ancho, GI y Retry son metadatos radiotap del receptor `wlo1`; no confirman entrega, corrección ni rendimiento de la carga. La captura es pasiva e independiente de la USB, pero comparte frecuencia y puede sufrir pérdidas de captura o contienda.
- Esta herramienta no sustituye la revisión del journal, de los contadores del kernel ni del resultado HTTP/SHA-256 de la transferencia.

## Validación offline

Desde la raíz:

```sh
python3 -B -m unittest discover -s tools -p 'test_observar_awdl_wlo1.py' -v
python3 -m py_compile tools/observar_awdl_wlo1.py tools/test_observar_awdl_wlo1.py
```

Las pruebas usan PCAP sintético y mocks: HT40/MCS7, VHT80/SGI, Retry, `AMPDU_STATUS` presente y ausente, filtrado por par/BSSID/frecuencia/FCS, diálogo ADDBA y Block Ack, recuento separado de Block Ack con al menos dos secuencias QoS sin `AMPDU_STATUS` (bitmap, wrap, duplicados, TID, sentido y expiración), ausencia de MAC/cargas en el JSON, preflight, limpieza del monitor ante errores e interrupciones y aceptación del código 124 de `timeout`. No se ejecutó ninguna prueba física ni se crearon interfaces reales durante el desarrollo.
