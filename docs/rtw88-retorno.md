# Retorno del RTL8821CU

El equipo usa rtw88_8821cu, USB a 480 Mb/s y Linux 7.3.4-100.fc43.
La velocidad nominal del bus no mide rendimiento Wi-Fi. El parámetro
switch_usb_mode ya está activado. No se cambiaron parámetros del módulo.

En las fuentes públicas de Linux consultadas el 15 de diciembre de 2026
(rama master, puede diferir de Fedora), [mac80211](https://github.com/torvalds/linux/blob/master/net/mac80211/tx.c)
solicita estado de transmisión en ieee80211_monitor_start_xmit.
[rtw88 USB](https://github.com/torvalds/linux/blob/master/drivers/net/wireless/realtek/rtw88/usb.c)
agrupa tramas en rtw_usb_tx_agg_skb y en la finalización USB deriva las
que solicitan estado a rtw_tx_report_enqueue. El [código de informes](https://github.com/torvalds/linux/blob/master/drivers/net/wireless/realtek/rtw88/tx.c)
usa un identificador de seis bits, conserva paquetes pendientes y rearma
un temporizador por inserción. Los 64 valores posibles no equivalen a
64 plazas garantizadas ni a una cantidad fija de memoria.

El registro local contiene avisos de informes ausentes del firmware,
pero ninguno entre 11:24:54 y 11:27:45, hora de la cuarta prueba. En el
kernel instalado 7.3.4-100.fc43, el binario de rtw88_core y las fuentes
Fedora fijan 500 ms para la RTL8821CU. El temporizador se rearma y el
aviso solo aparece al purgar. Los avisos de la prueba del 25 de diciembre,
el analizador offline y el parche candidato de 2500 ms USB están en
[rtw88-tx-reports.md](rtw88-tx-reports.md). No hay prueba directa de que
esta espera explique la memoria ocupada en AF_PACKET.

Ensayo optativo HYTSIDROP_TX_SNDBUF_EXPERIMENT=short. Pide 32 KiB y
comprueba 64 KiB efectivos en Linux. Se reduce la memoria en vuelo para
probar si la cola larga aumenta la latencia de las confirmaciones.
También podría aumentar EAGAIN, los descartes TAP o las pausas. Mantener
POLLOUT como en la cuarta recepción y comparar tiempo, integridad, pausas
y descartes. Para restaurar 512 KiB usar el valor 1 al relanzar el servicio.
Sin variable se conserva el valor del sistema.
