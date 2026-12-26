# Por qué conviene probar 5 GHz antes de cambiar el adaptador

15 de diciembre de 2026 · Hytsidrop · Fedora · RTL8821CU · AirDrop nativo

## Resultado práctico

Para este equipo, dejar el iPhone asociado a la red doméstica de 5 GHz es la primera opción. Conserva internet y el flujo Fotos → Compartir → AirDrop → Hytsidrop. El receptor Linux siguió en el canal 149 HT40+ durante las pruebas. La interfaz interna del PC estaba en 149/80 MHz. Ambas radios comparten frecuencia primaria de 5745 MHz. No se cambió el router.

El usuario confirmó la banda de 5 GHz en las dos últimas transferencias. La asociación anterior a 2,4 GHz es una hipótesis. El PC no verificó el canal del teléfono en el router. El nombre de la red y el canal del PC no bastan para establecerlo. «5G» en este ensayo designa Wi-Fi de 5 GHz, independiente de la red celular.

## Mismo iPhone 8, mismo video

Las cuatro copias tienen 546 691 545 bytes e idéntico SHA-256. Las opciones de rendimiento fueron 149 HT40+, 64 KiB efectivos, NAPI, GRO de 250 µs, POLLOUT y QUICKACK habitual. El servicio se reinició entre series. Las condiciones de tráfico doméstico y señal no están controladas.

| Hora local de fin | Asociación | Segundos | MB/s | Pausas estimadas | Media al descontarlas | Retry |
|---|---|---:|---:|---:|---:|---:|
| 16:33 | Habitual, banda sin verificar | 143,766 | 3,80 | 46,37 s | 5,61 MB/s | 1,88 % |
| 16:37 | Desconexión solicitada en Centro de control | 100,190 | 5,46 | 6,87 s | 5,86 MB/s | 1,61 % |
| 16:42 | Reconexión, banda sin verificar | 131,567 | 4,16 | 41,91 s | 6,10 MB/s | 2,26 % |
| 17:09 | 5 GHz confirmado por el usuario | 84,786 | 6,45 | 5,98 s | 6,94 MB/s | 1,84 % |

La última carga ahorró 46,781 s frente a la reconexión. Las pausas medidas se redujeron 35,93 s, equivalentes al 77 % del ahorro. El resto también incluye diferencias de aprovechamiento de las ráfagas, señal, pausas cortas y errores de muestreo. Hubo cero descartes TX adicionales en awdl0 entre las muestras parciales de cada carga. La cantidad de reintentos no varió lo suficiente para explicar por sí sola el patrón periódico.

El iPhone 14 (variante sin confirmar), también en 5 GHz, entregó 844 290 648 bytes en 123,827 s (6,82 MB/s). Las pausas sumaron 8,43 s, el 6,8 % del tiempo. Es otro video. La coincidencia del patrón es más útil que comparar directamente teléfonos.

## Qué cambia en la radio

[Apple documenta](https://support.apple.com/guide/security/airdrop-security-sec2261183f4/web) que AirDrop usa Bluetooth de baja energía y Wi-Fi directo entre dispositivos. El router no necesita transportar el video. Mantener el teléfono asociado al punto de acceso puede influir en cómo reparte el tiempo de su radio entre el enlace doméstico y AWDL. Cuando ambos coinciden en el mismo canal, el teléfono puede evitar algunas ausencias. Otra red de 5 GHz con un primario diferente podría dar otro resultado.

En la reconexión, 127 de las 129 muestras parciales incluyeron una secuencia de 11 de 16 intervalos en 149. Al usar la red de 5 GHz, las 84 muestras incluyeron una de 15 de 16 en 149 y ninguna de 11. En el 14 fueron 121 de 122 con 15. Son anuncios de pares próximos, sin identificar al emisor. El valor 2 en la secuencia no prueba que el router use el canal 2.

Cada intervalo extendido AWDL dura 65,536 ms. Un ciclo de 16 dura 1,048576 s. La secuencia de 11 deja 5/16 del ciclo fuera de 149 (31,25 %). La de 15 deja 1/16 (6,25 %). Los tiempos observados de 31,86 % y 7,06 % encajan con ese reparto. Las pausas de 135 y 205 ms de la reconexión dieron paso a una mediana de 70,09 ms en 5 GHz. Esto respalda la hipótesis de disponibilidad. El muestreo no demuestra la sintonía instantánea del teléfono.

## Confirmación y siguiente mejora

1. Mantener el perfil guardado y usar el video corto. Comparar 5 GHz, 2,4 GHz y 5 GHz en el mismo lugar, solo si ambas redes ya están disponibles. Confirmar banda y primario del teléfono en la lista de clientes del router cuando sea posible. No cambiar canales, separar nombres ni desactivar bandas del router para esta prueba. [Recomendaciones generales de Apple](https://support.apple.com/en-us/102766).
2. Si al volver a 2,4 GHz regresan las pausas dobles y al elegir 5 GHz desaparecen otra vez, repetir para estimar la variación. Si no regresan, comprobar primeramente el canal, el punto de acceso y el uso de la red. Para el uso diario, dejar el teléfono en la red rápida. La [desconexión temporal](https://support.apple.com/en-us/102412) queda como control opcional.
3. Validar posteriormente el video largo con 5 GHz confirmado. Separar las tasas por minuto y vigilar si la secuencia cambia. Los 3,93 MB/s de la carga larga anterior no permiten identificar retrospectivamente una banda.
4. A 5 GHz, incluso descontando las pausas de esta muestra, el ritmo estimado queda en 6,94 MB/s. Para 10 MB/s de media con un 7 % de pausas hacen falta unos 10,76 MB/s en el resto del tiempo. Enfocar las próximas pruebas en el rendimiento durante las ráfagas, con una referencia nueva en 5 GHz. Priorizar medir la agregación real y el coste de las confirmaciones. Mantener HT40+ mientras no se valide [VHT80 en esta tarjeta](vht80-rtl8821cu.md).

## Reproducción

Ejecutar desde la raíz `python3 -B tools/analizar_bandas.py target/diagnostico/serie10-1797369381` con los registros locales. Las filas 4, 5, 6, 9 y 10 de esta serie corresponden a las cinco cargas analizadas. Las capturas quedan fuera del repositorio. El programa usa una sola carga a la vez y asume que se registró cada reinicio del TAP y del reloj de radio. Verificar los intervalos antes de interpretar otras series. Los tiempos finales y tamaños proceden de «Hytsidrop saved upload». La mediana del crecimiento del parcial sirve para observar estabilidad y puede diferir de la media final.

Se incluye un margen de 1,1 s a cada lado del archivo parcial. Para comparar pausas se suma por ventana de 100 ms el máximo entre tramas con carga TCP cuando supera 65 ms y no excede 250 ms. Se excluyen así pausas extensas que pueden incluir la aceptación. Esta aproximación puede omitir pausas o incluir tráfico adyacente. Los tiempos de radio son de recepción en espacio de usuario. No sumar a esos huecos las esperas de retorno, que pueden solaparse. Ver [análisis temporal](pausas-awdl.md) y [límites de atribución](awdl-asociacion.md).

## Coincidencia exacta con un patrón publicado

La [sección 7.5 y la tabla 2 de Stute, Kreitschmann y Hollick, MobiCom 2018](https://arxiv.org/pdf/1808.03156) contienen las dos secuencias que encajan con los datos. La letra p representa el canal principal de AWDL, s el secundario e i el de infraestructura. Los autores trabajaron con el canal principal 44. Aquí el principal es 149.

| Patrón publicado | Intervalos 1–8 | Intervalos 9–16 |
|---|---|---|
| Data+Infra 75 % | p p p p p p i i | s p p p p p i i |
| Data 100 % | p p p p p p p p | s p p p p p p p |

Con p=149, s=6 e i=2, la primera fila reproduce exactamente la secuencia candidata lenta. Con i=149, ambas filas producen la misma secuencia rápida. Por ello, ver quince intervalos en 149 no permite decidir si el iPhone dejó de reservar tiempo para el router o si simplemente coincidieron ambos canales. El 75 % de la tabla incluye la ranura secundaria; solo 11/16 son del canal principal. La investigación de 2018 no demuestra cómo decide el iOS actual, pero sí aporta una explicación independiente de la cadencia observada. Verificar si la banda de 2,4 GHz del router usa realmente el canal 2 sería especialmente informativo.

La [revisión de fuentes sobre las bandas y AWDL](fuentes-bandas-awdl.md) distingue los resultados publicados en Mac de lo observado en los dos iPhone y explica los límites de la interpretación del canal 2.
