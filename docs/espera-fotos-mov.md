# Espera al compartir MOV desde Fotos

El 24 de diciembre el receptor procesó diez solicitudes individuales de Blackmagic Camera. Una correspondía al mismo nombre y tamaño que otra. Para los nueve MOV distintos guardados se cruzó la primera cabecera de /Ask de cada nombre con la etiqueta creation_time de ffprobe (UTC, resolución de un segundo) y la duración del video. Los nueve eran AVC High 3840 × 2160.

El intervalo entre esa etiqueta y /Ask varió de 4,1 a 35,0 s. La recta ajustada fue 1,36 s más 0,595 s por segundo de video (r ≈ 0,9996). Esto concuerda con una exportación de Fotos previa al envío. La etiqueta no mide el toque en el teléfono ni demuestra el códec original. La suma de los intervalos (158 s) tampoco predice cuánto tardará un lote si iOS prepara varios archivos en paralelo.

En el primer ensayo del lote, /Discover se recibió a las 08:53:32 locales. A las 08:56:13 el monitor solo había contabilizado un SYN a 8771, y el servidor una conexión y cero /Ask. El monitor puede perder tramas. El receptor solo debe ofrecer la aprobación cuando reciba los datos de la solicitud.

La segunda conexión se aceptó a las 08:56:20,805. En 16 ms llegó y se procesó una solicitud para diez archivos (628 632 006 bytes). Las rutas PHMediaFormatConversionRequest de Fotos corroboran la preparación de medios. Mako registró la notificación 34. A las 08:57:06,085 el emisor se desconectó antes de que el servidor recibiera aprobación. No hubo /Upload. Los 168,7 s desde /Discover incluyen el tiempo de selección, y los 45,3 s hasta la desconexión son específicos de esta prueba.

Para aislar la exportación, mantener la misma selección y elegir Compartir → Opciones → Formato → Actual en Fotos. Registrar la hora de selección del destinatario, de la primera conexión nueva y de /Ask, el número de archivos, y el resultado de /Upload. Comparar después los códecs, tamaños y fechas internas con la exportación automática. El nombre MOV describe el contenedor. El receptor ya anuncia las capacidades HEVC de [Owly #151](https://github.com/t4t5/owly/issues/151), pero la elección de exportación sigue en manos de iOS.
