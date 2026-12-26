# SGI40 optativo para AWDL TX BA en RTL8821CU

**Viable para solicitar el descriptor; recepción y rendimiento pendientes de medición.** HT40 MCS7 1SS pasa de 135 a 150 Mb/s PHY teóricos al reducir la guarda de 800 a 400 ns. El firmware puede ignorar la petición, aplicar fallback o reintentar. No se midió la tasa en el aire.

## Evidencia y límites

El cuerpo TLV7 aportado del iPhone 14 estándar, `00 00 6f 00 1f ff ff 00 00`, sigue el [formato compacto](ibss-compact-kernel.md). LE16 en +2 = `0x006f`: ancho 20/40 (bit 1), SGI40 (6), sin intolerancia 40 (14). El bit 5 por sí solo sería SGI20. `1f` son parámetros A-MPDU, y el primer `ff` en +5 incluye MCS7. No se usa el segundo flujo. Esto acredita un anuncio bajo la interpretación compacta del proyecto, no una asociación HT estándar ni una negociación de GI en ADDBA. La muestra histórica no autoriza sesiones nuevas: el alta v3 debe transportar el TLV real del par actual.

En Linux 7.3.4 `rtw88/main.c` (1591–1602) publica SGI40 si el ancho 40 está habilitado en `efuse.hw_cap`, MCS por flujo y TX definido. `tx.h` asigna `DATA_SHORT` a W5 bit 4; `tx.c` lo codifica desde `short_gi`. El registro compacto original descarta SGI. Añadirlo globalmente a `deflink.ht_cap` también cambiaría el control de tasa del firmware (`main.c`, 1299–1302). En su lugar, mac80211 guarda un indicador privado por estación, común a A y B, con la intersección del anuncio y las capacidades locales después de overrides. Requiere v3, HT40 5745/5755, SGI40 mutuo, MCS7 común y TX definido simétrico. Sin evidencia no se marca.

La selección de [USB release](rtw88-usb-release.md) mantiene sus filtros de RTL8821C USB, AWDL, BA operativa del mismo par y TID 3, A-MPDU, canal 149/151, ancho, MCS y política de tasa. SGI exige además la marca, ancho actual de estación 40, un flujo en estación y radio, ancho 40 en hardware y ausencia de CSA. Si falla solo esta última etapa queda LGI; si falla la base no se selecciona MCS7. La intersección no modifica los anuncios locales ni el perfil de reintentos.

## Reproducción offline

Con las fuentes de `target/diagnostico/rtw88-usb-release` ya construidas y el devel local `7.3.4-100.fc43.x86_64`:

```sh
bash tools/build_rtw88_sgi40.sh
python3 tools/test_rtw88_sgi40.py
```

Se copian solo fuentes y Makefiles en `target/diagnostico/rtw88-usb-release-sgi40`, rechazando un destino existente. Se aplican los dos parches incrementales y se reconstruyen mac80211 y rtw88 juntos con símbolos privados. No mezclar con módulos previos. Compilación offline correcta; se omitió BTF por falta de vmlinux y hubo aviso de versión de pahole. La prueba compila la condición de alta y el selector C de las fuentes resultantes en un entorno simulado: 20 casos, incluidos control, v2, SGI20 solo, ausencia de soporte local, BA inactiva, ancho, NSS, CSA, off-channel y tasa inyectada. No ejecuta el kernel ni simula firmware.

## Comparación

Usar **los mismos binarios nuevos** y los mismos parámetros de USB release (`awdl_ba_probe=1 awdl_ba_ht40_mcs7=1 awdl_ba_usb_release=1`) en ambos brazos. Única diferencia: `rtw88_core.awdl_ba_sgi40=0` (A, predeterminado) o `=1` (B), de solo lectura tras carga. Comparar deltas tras drenar colas:

- Ambos: `ht40_selected = sgi40_eligible + sgi40_skip_caps`, `ht40_desc_ok = ht40_selected`, ambos `*_desc_mismatch = 0`. Para comparación limpia exigir `sgi40_eligible > 0` y `sgi40_skip_caps = 0`.
- A: `sgi40_selected = sgi40_desc_ok = desc_short_gi = 0`.
- B: `sgi40_eligible = sgi40_selected = sgi40_desc_ok = desc_short_gi`. El último contador cubre todos los descriptores coincidentes: una discrepancia exige investigar tráfico ajeno o errores.

`ht40_desc_ok` contrasta QSEL, agregación, tasa, fallback, ancho y GI esperado; `sgi40_desc_ok` cuenta el subconjunto elegido con GI corto. Una finalización USB no demuestra Block Ack ni GI físico. Para afirmar mejora hacen falta observación independiente del GI y reintentos y medición de caudal útil bajo condiciones comparables.
