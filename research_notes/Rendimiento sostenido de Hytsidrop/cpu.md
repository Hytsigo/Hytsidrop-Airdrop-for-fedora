# Prioridad Linux, IRQ/xHCI, softIRQ, afinidad y CPU de Hytsidrop

Ámbito: investigación de solo lectura, sin `sudo`, sin tocar servicios ni dispositivos, sin delegar y sin commits. Consultas realizadas el 15 de diciembre de 2026 sobre Fedora 43 con kernel 7.3.4-100.fc43.x86_64. Se contrasting el estado real observado con la documentación del kernel, de systemd y con los docs del repo. No se incluyen datos personales (usuario, IP, MAC ni nombres de receptor). Las observaciones locales se distinguen explícitamente de lo que afirma la documentación.

## 1. Qué prioridad y política de CPU aplica hoy Hytsidrop

### Takeaway

Hytsidrop no fija prioridad, política de planificación ni afinidad de CPU: hereda `nice` 0 / `SCHED_OTHER` y el conjunto completo de 16 CPU. Su único control de recursos en cgroup es `MemoryMax=2G` (memoria), no CPU.

### Cited Findings

- La unidad [`hytsidrop@.service`](../../tools/hytsidrop@.service#L6-L13) declara `EnvironmentFile`, `Environment`, `ExecStart=/usr/local/libexec/hytsidrop/start-radio %i`, `KillMode=mixed`, `TimeoutStopSec=25` y `MemoryMax=2G`. No aparecen `Nice=`, `CPUSchedulingPolicy=`, `CPUSchedulingPriority=`, `CPUAffinity=`, `CPUWeight=`, `CPUQuota=` ni `AllowedCPUs=`.
- Los drop-ins activos son `mode.conf` (solo `Conflicts=`) y [`usb-rtl8821cu.conf`](../../tools/usb-rtl8821cu.conf), que únicamente activa `HYTSIDROP_TAP_GRO=1`, `HYTSIDROP_TX_POLLOUT_EXPERIMENT=1` y `HYTSIDROP_TX_SNDBUF_EXPERIMENT=short`.
- La cadena de arranque es `start-radio` → `adapter.sh` → `exec ./airdropd.sh` ([start-radio](../../tools/start-radio#L1-L6)); [install-system.sh](../../tools/install-system.sh) instala la unidad, escribe `/etc/hytsidrop.conf` y crea una regla polkit para `start`/`stop`/`restart`. Ningún script invoca `nice`, `renice`, `chrt` ni `taskset`.
- Observación local (`systemctl status hytsidrop@usb.service`, solo lectura): `Active: inactive (dead)`; drop-ins `10-timeout-abort.conf`, `mode.conf`, `usb-rtl8821cu.conf`; el journal de la última ejecución registra `Consumed 2min 43.622s CPU time, 2G memory peak` y eventos `POLLERR/POLLHUP` y `monitor interface down/gone/re-enumerated ... iface=mon0 was_ifindex=4 now_ifindex=0`. El arranque se hizo vía `runuser`, según el journal.
- Según [systemd.exec(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html), `Nice=` va de −20 a 19, `CPUSchedulingPolicy=` admite `other`, `batch`, `idle`, `fifo`, `rr`, `ext`, `CPUSchedulingPriority=` usa 1–99 para políticas en tiempo real y `CPUAffinity=` fija la afinidad. Según [systemd.resource-control(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html), `CPUWeight=` controla `cpu.weight` (1–10000, valor por defecto 100), `CPUQuota=` controla `cpu.max` y `AllowedCPUs=` controla `cpuset`.

### Inferences

- Al no haber ajustes en la unidad, el kernel aplica CFS/`SCHED_OTHER`, `nice` 0 y afinidad a todas las CPU, salvo lo que herede del árbol de cgroups; el único límite activo es memoria (`MemoryMax=2G` → `memory.max`).
- Los 2 min 43 s de tiempo de CPU consumidos en una ejecución indican que el servicio es intensivo en CPU incluso sin prioridad elevada, pero el journal no separa `filin` de `luftlift` ni indica saturación por núcleo.
- Los eventos de interfaz y `POLLERR` son coherentes con el adaptador USB; conviene separar causas de radio/USB de causas de planificación antes de atribuir lentitud a la CPU.

### Gaps

- No se pudo confirmar `ni`, `cls`, `rtpri`, `psr` ni `Cpus_allowed_list` de `filin`/`luftlift` porque el servicio estaba inactivo al consultar. La afirmación "`nice` 0 / `SCHED_OTHER`" es inferida de la unidad y de la cadena de arranque, no observada en un proceso vivo.
- El journal no reporta fracción de uso por proceso ni picos por núcleo; hace falta una medición durante una transferencia activa.

## 2. Estado real de las IRQ xHCI y de los softIRQ

### Takeaway

El adaptador Wi-Fi USB de Hytsidrop (`rtw88_8821cu` sobre `rtw88_usb`) comparte los controladores xHCI. `irqbalance` ha confinado esas IRQ a pares de CPU (4–5 y 12–13), y los contadores de softIRQ acumulados muestran una concentración acusada en CPU4, CPU11 y CPU13.

### Cited Findings

- Observación local: `uname -r` = 7.3.4-100.fc43.x86_64; `nproc` = 16; `lscpu` = AMD Ryzen 7 5700U, 2 hilos por núcleo, 8 núcleos, 1 socket, 1 nodo NUMA (CPU 0–15).
- Observación local: `wlp3s0f4u2` usa driver `rtw88_8821cu` vía `rtw88_usb` (USB); `wlo1` usa `rtw88_8821ce` vía `rtw88_pci` (PCIe). `lsmod` muestra cargados `rtw88_usb`, `rtw88_pci`, `rtw88_core`, `mac80211` y `cfg80211`.
- Observación local (`/proc/interrupts`): IRQ 39 `xhci_hcd` (0000:03:00.3), 459 interrupciones en CPU12 y 120442 en CPU13; IRQ 48 `xhci_hcd` (0000:03:00.4), 3105409 en CPU4 y 18168 en CPU13; IRQ 84 `rtw88_pci` (0000:01:00.0), 47415 en CPU3 y 1737024 en CPU11.
- Observación local: `/proc/irq/default_smp_affinity` = `ffff` (todas las CPU); `smp_affinity_list`: IRQ 39 → `12-13`, IRQ 48 → `4-5`, IRQ 84 → `11`.
- Observación local: `irqbalance.service` está `active (running)` y habilitado. Según [irqbalance: design and internals](https://blogs.oracle.com/linux/irqbalance-design-and-internals) y [RHEL 10: tuning IRQ balancing](https://docs.redhat.com/en/documentation/RED_HAT_ENTERPRISE_LINUX/10/html/network_troubleshooting_and_performance_tuning/tuning-irq-balancing), `irqbalance` reequilibra cada 10 s leyendo `/proc/interrupts` y `/proc/stat`, respeta la preferencia de nodo del controlador y advierte que desactivarlo puede perjudicar el rendimiento de red. [irqbalance(1)](https://manpages.debian.org/trixie/irqbalance/irqbalance.1.en.html) documenta `--banirq`/`--banmod` para excluir IRQ o módulos del balanceo.
- Observación local (`/proc/softirqs`, acumulado desde el arranque): `NET_RX` CPU0 848877, CPU4 1285790, CPU11 1300640, CPU12 269701; `TASKLET` CPU4 4825594; `HI` CPU13 120107 y CPU12 195; `TIMER` CPU4 310139 y CPU11 194201.
- La documentación [NAPI](https://docs.kernel.org/networking/napi.html) explica que el controlador programa el sondeo NAPI desde el manejador de IRQ y que el procesamiento ocurre normalmente en contexto de softirq, con opción de hilos de kernel; cuando el trabajo de softirq consume muchos ciclos, el kernel despierta `ksoftirqd/<cpu>` ([NAPI updates](https://people.kernel.org/kuba/napi-updates)). La misma página documenta que `gro_flush_timeout` se reutiliza para la coalescencia de software de NAPI y que `napi_defer_hard_irqs` controla los sondeos vacíos consecutivos (equivalentes netdev-genl `gro-flush-timeout` y `napi-defer-hard-irqs`).
- [SMP IRQ affinity](https://docs.kernel.org/core-api/irq/irq-affinity.html) establece que `/proc/irq/IRQ#/smp_affinity` es una máscara de CPU permitidas, que no se pueden desactivar todas y que el valor por defecto es todas las CPU (`0xffffffff`, aquí `ffff` en 16 CPU). [RHEL 9: CPU tuning](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/monitoring_and_managing_system_status_and_performance/configuring-an-operating-system-to-optimize-cpu-utilization_monitoring-and-managing-system-status-and-performance) recomienda colocar la afinidad de la IRQ y la del proceso en la misma CPU o núcleo para compartir líneas de caché.

### Inferences

- `irqbalance` ya ha reducido las IRQ de xHCI y del Wi-Fi a subconjuntos pequeños; cualquier escritura manual en `smp_affinity` sin banear esas IRQ será revertida en el siguiente ciclo (~10 s).
- La concentración de `NET_RX`/`TASKLET` en CPU4 y CPU11 y de `HI` en CPU13 sugiere que el trabajo de red no está repartido por igual. No prueba por sí sola pérdida de rendimiento: son contadores acumulados desde el arranque y mezclan el tráfico de todas las interfaces.
- El perfil "USB RTL8821CU" del repo coincide con el driver observado (`rtw88_8821cu`/`rtw88_usb`), pero en `/proc/interrupts` no aparece una línea etiquetada como `rtw88_usb`: el tráfico del adaptador USB se contabiliza dentro de las líneas `xhci_hcd`, mientras que la línea `rtw88_pci` corresponde a la otra tarjeta.

### Gaps

- No existe una línea IRQ separada para el dispositivo USB; no se puede aislar su carga dentro de xHCI con estos contadores.
- Los contadores son acumulativos: sin dos lecturas separadas por una transferencia no se conoce la tasa real durante Hytsidrop.

## 3. Palancas de cgroup/systemd y riesgos de tocarlas

### Takeaway

Las palancas existentes (`Nice`, `CPUAffinity`, `CPUWeight`/`CPUQuota`, `AllowedCPUs`, utilization clamping) son jerárquicas y algunas requieren privilegios. `CPUQuota` mal dimensionado y las políticas en tiempo real son las más peligrosas: pueden estrangular o inmovilizar el servicio; además, `Nice`/`CPUWeight` no afectan al manejo de IRQ ni de softIRQ del kernel.

### Cited Findings

- [Control Group v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) define `cpu.weight` (1–10000, defecto 100), `cpu.weight.nice` (interfaz alternativa en escala −20…19), `cpu.max` con formato `$MAX $PERIOD` (defecto `max 100000`), `cpu.uclamp.min`/`cpu.uclamp.max` como pistas de frecuencia para `schedutil`, y `cpu.stat` con `usage_usec`, `user_usec`, `system_usec`, `nr_periods`, `nr_throttled` y `throttled_usec`.
- La misma fuente advierte que el controlador `cpu` de cgroup v2 no controla el ancho de banda de procesos en tiempo real y que, con `CONFIG_RT_GROUP_SCHED`, solo puede activarse si todos los procesos RT están en el cgroup raíz. También describe `cpu.pressure` e `irq.pressure` (PSI de CPU y de IRQ/softIRQ), la restricción *top-down* de `cgroup.subtree_control` y la regla de que un cgroup no hoja con procesos propios no puede distribuir controladores *domain*.
- [systemd.resource-control(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html): `CPUQuota=20%` limita el servicio a como máximo el 20 % de un CPU; `CPUWeight=idle` (`cpu.idle`) solo recibe CPU cuando no hay otros procesos ejecutándose; los controladores se habilitan automáticamente al configurar estas opciones.
- Observación local: `cgroup.controllers` = `cpuset cpu io memory hugetlb pids rdma misc dmem`; existe `system.slice/system-hytsidrop.slice`, pero el subdirectorio `hytsidrop@usb.service` no existe mientras el servicio está inactivo; `cpu.stat` del root reporta `usage_usec 3676293750`, `user_usec 2226197427`, `system_usec 1450096323`, `nr_throttled 0`.
- Observación local: existen `/proc/pressure/cpu` (`some ... total=24307721`), `/proc/pressure/io` (`some ... total=27344378`) y `/proc/pressure/irq` (`full ... total=42614410`), en microsegundos.
- [irqbalance(1)](https://manpages.debian.org/trixie/irqbalance/irqbalance.1.en.html) y [irqbalance internals](https://blogs.oracle.com/linux/irqbalance-design-and-internals) confirman que el balanceo automático puede revertir afinidades manuales y que excluir IRQ exige `banirq`/`banmod`.

### Inferences

- El repo ya tiene el punto de partida de medición: [medir_tcp.py](../../tools/medir_tcp.py#L24-L64) lee `cgroup.procs` y calcula `filin_cpu_ms`/`luftlift_cpu_ms` a partir de `utime+stime` de `/proc/<pid>/stat`, y guarda `Dirty`/`Writeback` y PSI de E/S; [diagnostico-largo.md](../../docs/diagnostico-largo.md#L89-L96) indica dividir el delta de ms por el intervalo para obtener la fracción de un núcleo.
- `CPUQuota=` es el ajuste más peligroso: fijarlo por debajo del consumo real de varios núcleos introduciría `nr_throttled` y empeoraría la transferencia. Hoy no hay `cpu.max`, por eso no se reporta estrangulamiento.
- `Nice=` y `CPUWeight=` solo afectan a procesos de la clase *fair* (CFS); no modifican el trabajo en contexto de interrupción/softIRQ, y la función *autogroup* del planificador puede confundir su interpretación.
- Alinear la afinidad del proceso con la IRQ (p. ej. CPU 4–5 o 12–13) es la palanca con mejor justificación teórica (localidad de caché), pero reduce la flexibilidad de `irqbalance` y puede concentrar carga térmica en un par de hilos SMT.
- Cualquier cambio en la unidad exige `systemctl daemon-reload` y reiniciar el servicio, lo que interrumpe una transferencia: no es una operación "sin tocar servicios". Corresponde al coordinador, no a esta investigación.

### Gaps

- No se verificó `CONFIG_RT_GROUP_SCHED` en el kernel en ejecución (no disponible de forma fiable sin privilegios), por lo que se desconoce si el controlador `cpu` podría activarse con procesos RT presentes.
- No hay evidencia en el repo de que se hayan medido alguna vez `nr_throttled`, `cpu.pressure` ni `irq.pressure` durante una transferencia.

## 4. Propuesta A/B y qué sería medible

### Takeaway

El A/B debe hacerse con transferencias pareadas del mismo archivo y el mismo tramo central, comparando siempre contra la configuración actual como control. El único cambio ejecutable sin `sudo` es el perfil de usuario (NAPI/GRO, ya presente en el repo); afinidad, `nice` y cgroup requieren que otra persona aplique un drop-in con privilegios. Este rol solo propone: no ejecutó ningún A/B ni modificó nada.

### Cited Findings

- [medir_colas.py](../../tools/medir_colas.py#L32-L71) lee `gro_flush_timeout`, estadísticas de `tc -j -s qdisc show dev`, `ss -0 -a -m -n -O`, y los endpoints `/rx-metrics?n=1` y `/peers`; [medir_tcp.py](../../tools/medir_tcp.py#L83-L158) captura `recv_q`, `rmem_alloc`, `rcv_buf`, PSI de E/S, `Dirty`/`Writeback` y CPU por proceso.
- [plan-10-mbs.md](../../docs/plan-10-mbs.md#L18) prescribe separar sesiones al recrear `awdl0`, mantener fijo `SO_SNDBUF` efectivo y registrar por MB ACK, `EAGAIN`, descartes, segmentos fuera de orden, bit Retry, pausas máximas, caudal, CPU y tiempos de retención. [diagnostico-largo.md](../../docs/diagnostico-largo.md#L78-L79) propone muestrear 1/s `Recv-Q`/`skmem`, CPU de `filin`/`luftlift`, `Dirty`/`Writeback` y `/proc/pressure/io`, guardando solo agregados.
- [NAPI](https://docs.kernel.org/networking/napi.html) documenta `gro_flush_timeout` y `napi_defer_hard_irqs` como perillas de cohesión software, configurables también por netdev-genl.
- El repo ya contiene un A/B previo: [usb-rtl8821cu.conf](../../tools/usb-rtl8821cu.conf) y [velocidad-airdrop.md](../../docs/velocidad-airdrop.md#L271) documentan que, con el mismo vídeo de 546 691 545 bytes, al activar NAPI/GRO los ACK sin datos bajaron de 240 524 a 93 006 y se obtuvieron 82,401 s y 6,63 MB/s; es una comparación individual, no una media.
- [SMP IRQ affinity](https://docs.kernel.org/core-api/irq/irq-affinity.html) y [irqbalance internals](https://blogs.oracle.com/linux/irqbalance-design-and-internals) recuerdan que los contadores de IRQ son acumulativos y requieren deltas, y que el balanceo automático puede reescribir la afinidad.

### Inferences

Propuesta concreta (ningún brazo fue ejecutado aquí):

- **A (control):** unidad sin opciones de CPU, `irqbalance` activo, perfil `usb-rtl8821cu.conf` actual. Misma transferencia, mismo archivo y mismo tramo central.
- **B1 (bajo riesgo, requiere `sudo` para aplicar drop-in):** añadir `Nice=-5` —o, alternativamente, `CPUWeight=200`— al drop-in `hytsidrop@usb.service.d/`. No toca IRQ; comprueba si la prioridad CFS del proceso importa.
- **B2 (mayor riesgo, requiere `sudo`):** además, `AllowedCPUs=4-5` o `12-13` para alinear `filin`/`luftlift` con la afinidad observada de xHCI, junto con `irqbalance --banirq=39 --banirq=48`. Requiere verificar que no aparezca `nr_throttled` y vigilar la concentración térmica en hilos SMT.
- **B3 (sin `sudo`, ya habilitable en el repo):** variar solo el perfil de userspace (`HYTSIDROP_TAP_GRO` / `gro_flush_timeout` / `HYTSIDROP_TX_POLLOUT_EXPERIMENT`), conservando el binario y el perfil funcionales. Es el brazo de menor riesgo y ya tiene precedente documentado.

Métricas primarias (comparar en el mismo tramo, p. ej. 15–75 s): MB/s y tiempo total del archivo con SHA-256 conocido, ACK/MB, huecos de 5–20 ms y >65 ms, `EAGAIN` y secuencia/Retry.

Métricas de CPU/IRQ/softIRQ (siempre como deltas entre dos lecturas): IRQ 39 y 48 de `/proc/interrupts`; `NET_RX`, `TASKLET`, `HI`, `TIMER` por CPU de `/proc/softirqs`; `/proc/pressure/irq` (`full`) y `/proc/pressure/cpu` (`some`); `cpu.stat` del cgroup del servicio (`usage_usec`, `user_usec`, `system_usec`, `nr_throttled`, `throttled_usec`); `filin_cpu_ms`/`luftlift_cpu_ms` por segundo; `Dirty`/`Writeback` y PSI de E/S.

Verificación de que el brazo se aplicó: `ps -o pid,cls,rtpri,pri,ni,psr`; `/proc/<pid>/status` (`Cpus_allowed_list`); `/proc/irq/{39,48}/smp_affinity_list`; `systemctl show -p Nice,CPUSchedulingPolicy,CPUWeight,CPUQuota,AllowedCPUs hytsidrop@usb.service`.

Riesgos del diseño: el reinicio entre brazos interrumpe la transferencia; `irqbalance` revierte afinidades no baneadas; `CPUQuota` puede introducir estrangulamiento; la afinidad fija puede concentrar calor en hilos SMT; los propios medidores tienen coste de CPU (señalado en `diagnostico-largo.md`); y la comparación deja de ser válida si el tramo central no es equivalente. Solo se conservarán agregados anónimos.

### Gaps

- No se ejecutó ningún A/B: el servicio estaba inactivo y este rol es únicamente de investigación; la propuesta queda para el coordinador.
- Sin acceso a métricas del iPhone/emisor no se puede separar el *backpressure* local (CPU, escritura, USB) de la disponibilidad del par, tal como ya señala `diagnostico-largo.md`.
- No se midió la tasa real de IRQ/softIRQ durante una transferencia, porque no había transferencia activa durante las consultas.
