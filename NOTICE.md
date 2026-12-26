# Origen y licencia

Hytsidrop deriva de [alexfrih/airdropd](https://github.com/alexfrih/airdropd/tree/4b908baf7c49e9c664ac7314bd07cf7f7a88730c), revisión 4b908baf7c49e9c664ac7314bd07cf7f7a88730c. Conserva la licencia [GNU GPL versión 3 exclusivamente](LICENSE) y los derechos de sus respectivos autores. Se distribuye sin garantía.

El proyecto original reconoce [ayourtch-llm/opendrop-rs](https://github.com/ayourtch-llm/opendrop-rs) y el trabajo de ingeniería inversa de SEEMOO Lab en [owl](https://github.com/seemoo-lab/owl) y [opendrop](https://github.com/seemoo-lab/opendrop).

Los cambios de Hytsidrop del 14 de diciembre de 2026 incluyen el perfil Realtek, ajustes de descubrimiento y sincronización AWDL, mDNS, recepción por bloques, confirmación gráfica, integración con systemd y el escritorio, búsqueda BLE y envío desde Python. Se adaptaron el espacio de trabajo Cargo, filin-rs, luftlift-rs y tools/airdropd.sh. Las discusiones de Owly [#156](https://github.com/t4t5/owly/pull/156) y [#131](https://github.com/t4t5/owly/pull/131) sirvieron de referencia técnica, en particular para separar el identificador de la red auxiliar.

AirDrop es una marca de Apple. Este proyecto es independiente de Apple.

El 15 de diciembre de 2026 se añadió la negociación de formatos multimedia v3 y el aviso de descubrimiento. Referencias técnicas de interoperabilidad con iOS en [Owly #151](https://github.com/t4t5/owly/issues/151) y [NekoDrop #444](https://github.com/zheznanohana/nekodrop/pull/444).

El 15 de diciembre de 2026 se añadió la medición del progreso y la negociación experimental de Block Ack según IEEE 802.11 y [AWDL-15 de Owly](https://github.com/t4t5/owly/blob/main/docs/SPEC.md).

La extensión de archivos grandes del 15 de diciembre de 2026 sigue la estructura afio large ASCII documentada en [libarchive](https://github.com/libarchive/libarchive/blob/master/libarchive/archive_read_support_format_cpio.c). Véase también [Lares #121](https://github.com/NahuelGenchi/lares/pull/121).

En diciembre de 2026 se añadieron perfiles adaptativos de envío, instrumentación de colas, pruebas de rendimiento y experimentos con RTL8821CU. Los archivos de patches/ contienen cambios para mac80211 y rtw88 del kernel Linux. Los fragmentos del kernel y los parches de terceros conservan los derechos y las condiciones de sus fuentes. El parche de tiempo de espera de informes TX conserva la atribución y el enlace a la propuesta original en linux-wireless.

El panel GTK 3 y el menú de Hytsidrop se inspiran en las referencias visuales de [la ventana](https://github.com/alexfrih/airdropd/blob/main/docs/window.png) y [la bandeja](https://github.com/alexfrih/airdropd/blob/main/docs/tray.png) de airdropd. Las capturas del README se generaron con Hytsidrop en una sesión virtual.
