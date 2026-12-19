# Una Ubuntu limpia con systemd de verdad, para probar el instalador y las
# actualizaciones de lasecre (docs/lasecre/plan-instalar.md §7). Lo que trae
# una Ubuntu server recién instalada y nada más: ni uv, ni Hermes, ni lasecre.
FROM ubuntu:24.04
LABEL lasecre-limpia=1
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      systemd systemd-sysv dbus dbus-user-session libpam-systemd \
      git curl ca-certificates tzdata python3 openssl openssh-client tar \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -m -s /bin/bash marta \
 # Lo que no hace falta en un contenedor y solo ensucia el arranque.
 && systemctl mask systemd-resolved.service systemd-networkd.service \
      systemd-timesyncd.service getty@tty1.service console-getty.service 2>/dev/null || true
STOPSIGNAL SIGRTMIN+3
# Docker monta /sys/fs/cgroup en solo lectura; con SYS_ADMIN y su propio
# cgroupns se vuelve a montar en escritura solo para este contenedor.
CMD ["/bin/bash", "-c", "mount -o remount,rw /sys/fs/cgroup && exec /sbin/init"]
