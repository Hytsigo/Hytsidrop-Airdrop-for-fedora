# Preflight del AP auxiliar VHT80 en RTL8821CU

**Mantener 149 HT40+ para la recepción habitual.** El AP VHT80 es un candidato para el RTL8821CU con `rtw88`, no una ruta AWDL validada. El AP reemplazaría al IBSS en la USB y compartiría su contexto de canal con un monitor pasivo; no se añade como segundo puerto de hardware ni conserva una asociación de estación en esa radio. Véase el [análisis de VHT80](vht80-rtl8821cu.md).

## Comprobación en seco

Desde el repositorio, con Python 3.9+, `iw`, `ip` y `ethtool`, sin privilegios elevados:

```sh
iw dev
python3 tools/vht80-preflight.py wlp3s0f3u1u3 --uplink wlo1
```

Usa la interfaz **managed de la USB** que aparezca en `iw dev`; su nombre y el número de PHY pueden cambiar al reconectar. La herramienta consulta el driver, las VIF, las rutas por defecto de IPv4/IPv6 de la tabla principal y la regulación visible; busca `hostapd` en `PATH` sin ejecutarlo. No escanea, configura ni levanta interfaces. La comprobación regulatoria es conservadora: requiere los cuatro subcanales disponibles y una regla que cubra el bloque entero sin DFS ni restricciones de inicio de emisión. No reemplaza la comprobación del país físico ni la decisión del kernel para el AP real.

| Salida | Significado |
| --- | --- |
| `0` | Candidato en seco: pasó las comprobaciones básicas. No verifica rfkill, gestión por NetworkManager, opciones de compilación de hostapd ni funcionamiento en RF. |
| `1` | Bloqueado: faltan requisitos o hay un contexto en uso. |
| `2` | Argumentos inválidos o consulta incompleta. |

**Resultado local (25 de diciembre de 2026):** el USB `wlp3s0f3u1u3` (`phy23`, `rtw88_8821cu`) anuncia AP, monitor de software y VHT en 5 GHz. Con `CO` eran visibles 149/153/157/161; `wlo1` mantenía la ruta por defecto en otro PHY. El preflight devolvió `1`: no hay `hostapd` y `awdlibss0` sigue ocupando el contexto de hardware de la USB en 149/HT40+. No se inició ningún AP.

## Perfil y reversión para un ensayo posterior

La [plantilla de hostapd](../tools/vht80-hostapd.conf.example) deja sin completar la interfaz y el país. Fija 149 (5745 MHz), extensión HT40+ y VHT80 con centro 155 (5775 MHz); no configura puente, direccionamiento, DHCP, NAT ni DNS. El SSID oculto y la admisión cerrada están pensados para que el teléfono siga en su red habitual, pero el AP emitiría beacons y podría competir por aire con `wlo1`. La plantilla no se ha probado con un binario de hostapd.

Solo para una ventana de ensayo con emisiones autorizadas:

1. Guardar el estado previo de la USB y de `wlo1`: controlador, MAC, tipos de interfaz, anchos, rutas y quién gestiona cada interfaz. Usar el país físico vigente; no forzar un cambio de dominio para habilitar 149. Comprobar rfkill y una build de hostapd con `nl80211` y 802.11ac.
2. Liberar solo el perfil AWDL de la USB: el AP debe tomar el lugar del IBSS, sin otra VIF de hardware levantada. Mantener `wlo1` asociada y sin cambios de red. El AP temporal debe usar la MAC receptora efectiva de AWDL, compartida con el monitor, el TAP y la identidad de filin. Verificar en la VIF AP **149 / 80 MHz / centro 5775 MHz**; si baja a 20/40 o cambia de primario, dar el ensayo por fallido en lugar de intentar sintonizar el monitor por separado.
3. Empezar con captura pasiva. El arranque normal recrea IBSS. Usar el modo externo descrito abajo. Para ensayar el anuncio VHT faltan capacidades reales de **1 flujo** en el TLV 17. Son trabajos fuera de este preflight.
4. Para cerrar el ensayo, detener la instancia temporal de hostapd, retirar solo las VIF creadas para la prueba y restaurar la MAC, el tipo y la gestión previa de la USB. Recuperar el perfil habitual y verificar `awdlibss0` en **149 / 40 MHz / centro 5755 MHz**, `mon0` con la MAC esperada y `wlo1` con su conexión y ruta de referencia. Si se ejecuta solo el preflight, no hay nada que revertir.

Para dar el perfil por válido, hace falta observar RX AWDL VHT80 de **1 flujo** con un par no asociado al AP y correlacionar el ACK inmediato en una captura independiente. Comprobar también Block Ack si hay A-MPDU, inyección de retorno, descubrimiento y transferencias completas reproducibles frente al control HT40+. El ancho que muestra `iw` no demuestra ninguno de esos resultados.

## Modo externo de filin

Se extrajo localmente el ejecutable de Fedora 43 tras verificar el RPM con rpmkeys. Se comprobó la versión 2.11 sin iniciar el AP. Al repetir el diagnóstico con el siguiente comando, solo quedó el bloqueo del IBSS activo.

```sh
PATH="$PWD/target/diagnostico/vht80/usr/bin:$PATH" python3 tools/vht80-preflight.py wlp3s0f3u1u3
```

Con el AP ya activo, definir `HYTSIDROP_VHT80_AP` con el nombre de su interfaz únicamente para el proceso experimental de filin con `-F -N -c 149`. Antes de abrir el TAP, filin consulta ambas interfaces mediante `/usr/bin/iw`. Exige AP y monitor con idénticos wiphy y MAC, primario 149, ancho 80 MHz y centro 5775 MHz. Omite resintonizar al inicio y durante los cambios de ventana, manteniendo el temporizador. La validación es inicial. Si cae el AP hay que detener el ensayo. Este modo no modifica la tasa de inyección HT40 ni anuncia por sí mismo VHT al teléfono.
