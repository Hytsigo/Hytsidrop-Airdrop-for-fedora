# Ensayo de ACK TCP en recepción

En Linux, `HYTSIDROP_UPLOAD_ACK_AUTO=1` habilita el paso TCP del
[plan de 10 MB/s](../../docs/plan-10-mbs.md). Sin la variable o con otro valor
se conserva el comportamiento habitual. La variable se lee al iniciar el receptor.

Solo un `POST /Upload` entra en el experimento. Se sigue rearmando `TCP_QUICKACK`
durante TLS, las cabeceras, `/Discover`, `/Ask`, `100 Continue` y el primer MiB
leído del socket durante el cuerpo. Se cuentan bytes TCP entregados a TLS, no
bytes de archivo: el umbral funciona también sin `Content-Length` y deja fuera
las cargas pequeñas. A partir del umbral se deja de rearmar la opción tras cada
lectura. No se fija `TCP_QUICKACK=0`, ni se filtran ACK: Linux decide cuándo emitirlos.

El rearme habitual se recupera al terminar de leer el cuerpo o al fallar esa
lectura. Esto ocurre antes de la respuesta final y de cualquier petición
posterior en la misma conexión. En recepción en streaming, se recupera al
reconocer el tráiler del archivo y antes de publicar los ficheros. Para chunked
con búfer, también antes de consumir los tráileres HTTP o de esperar el chunk
final si el decodificador ya reconoció el final del archivo. Sin un marcador de
final conocido de antemano, algunos bytes finales pueden haberse leído todavía
con la política automática; el rearme intenta adelantar cualquier ACK pendiente.

**Puede aumentar las pausas.** Un ACK diferido puede salir cuando el iPhone ya
haya cambiado de canal AWDL. La pérdida de una oportunidad de ACK puede sumar
reintentos de radio o hacer esperar al emisor por su ventana TCP. El efecto
opuesto también es posible: menos ACK pueden aliviar la cola de retorno. Una
prueba local de la ruta HTTP/TLS no mide ninguno de esos efectos.

En el ensayo A/B, con el mismo archivo, teléfono y configuración de radio,
comparar ACK/MB, caudal sostenido, pausa máxima y tiempo acumulado en pausas.
Comprobar que el iPhone reconoce la confirmación final y verificar el SHA-256
cuando la exportación es idéntica. Si aumentan las pausas o falla el cierre, retirar
la variable entre transferencias y volver al control.
