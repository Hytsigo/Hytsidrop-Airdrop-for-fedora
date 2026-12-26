# Diagnóstico local de TX A-MPDU

Desde la raíz del proyecto, con Python 3 e `iw`, sin elevar privilegios:

```bash
python3 -B tools/diagnosticar_ampdu.py
```

Para verificar **la RA unicast del par AWDL durante la transferencia**, introdúcela
sin eco en Bash. No uses la MAC de una interfaz local, ni una dirección del par
obtenida de otra red. Si no conoces la RA, omite `--par-stdin`.

```bash
if IFS= read -rs -p 'RA AWDL del par: ' ra; then
    printf '\n' >&2
    printf '%s\n' "$ra" | python3 -B tools/diagnosticar_ampdu.py --par-stdin
fi
unset ra
```

`--interfaz` permite seleccionar otra VIF IBSS. La herramienta lee `iw dev … info`,
`link` y `station dump`; nunca imprime sus salidas originales. Si la RA aparece
en el dump y `info` identifica el PHY, intenta leer `agg_status` y `ht_capa`
solo de esa estación en el debugfs existente. No cambia la configuración ni inicia
una transferencia o captura.

- `bssid_ibss_vs_awdl_filin`: compara el BSSID de `Joined IBSS` con el que usa
  filin para AWDL. No mide el BSSID de un paquete recibido. Una diferencia es
  relevante para el filtro IBSS descrito en [ampdu-driver.md](../docs/ampdu-driver.md).
- `estacion_del_par`: `ausente` significa que el dump leído no contiene la RA;
  `indeterminado` significa que no se pudo verificar. Sin RA no se atribuye
  ninguna entrada al par, aunque solo haya una. Una entrada de `iw` no acredita
  por sí sola que rtw88 haya registrado la estación. HT y WMM se informan solo
  si la fuente correspondiente los declara explícitamente.
- `contexto_tx_por_tid`: `true` significa que `agg_status` muestra un objeto
  `tid_tx` para ese TID en mac80211; un acuerdo RX no cuenta. `false` significa
  que la tabla muestra `TX=0`. `null` significa que no se verificó la tabla,
  por ejemplo por permisos, debugfs no visible o formato no reconocido. No hace
  falta montar debugfs para usar el diagnóstico.
- `tx_operacional` queda `no_verificado`: el objeto `tid_tx` no acredita
  `TX_OPERATIONAL`, el descriptor de rtw88 ni un A-MPDU por aire. Para ello se
  necesita evidencia adicional del kernel y de una captura independiente según
  la guía. Las lecturas son secuenciales; un único resultado no cubre toda la
  transferencia. Código de salida 0 significa que se emitió el JSON, no que se
  cumplieran los requisitos.

Pruebas sintéticas sin radio ni privilegios:

```bash
python3 -B -m unittest tools.test_diagnosticar_ampdu
```

## Contraste con captura independiente

`tools/resumir_aire.py` conserva en `usb_tx_ampdu_evidence` dos contadores de la captura. `tx_ampdu_multi` indica que se observaron al menos dos secuencias distintas para una misma referencia, par y TID. `tx_ampdu_ba_match` requiere además que un Block Ack comprimido del par cubra al menos dos de esas secuencias. No dividir los contadores para calcular éxito. Una ventana puede cortar el grupo y su confirmación, y hay radios que no entregan la referencia. Un diccionario vacío significa que no se observó evidencia suficiente. `usb_tx_aggregates_by_rate` describe A-MSDU y se interpreta por separado.
