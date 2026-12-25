#!/bin/sh
# IALABHOME: monta solo, de SOLO LECTURA, todo pincho USB en /media/ialabhome-usb/<nombre>, esté puesto
# desde el arranque o se enchufe después. Así IALABHOME encuentra la copia de Home Assistant sola.
BASE=/media/ialabhome-usb
mkdir -p "$BASE"
while true; do
  for DEV in /dev/sd*[0-9] /dev/sd[a-z]; do
    [ -b "$DEV" ] || continue
    udevadm info -q property -n "$DEV" 2>/dev/null | grep -q '^ID_BUS=usb' || continue
    udevadm info -q property -n "$DEV" 2>/dev/null | grep -q '^ID_FS_USAGE=filesystem' || continue
    findmnt -rn -S "$DEV" >/dev/null 2>&1 && continue          # ya montado (aquí o en otro sitio)
    DIR="$BASE/$(basename "$DEV")"
    mkdir -p "$DIR"
    mount -o ro,nosuid,nodev,noexec,umask=022 "$DEV" "$DIR" 2>/dev/null \
      || mount -o ro,nosuid,nodev,noexec "$DEV" "$DIR" 2>/dev/null \
      || mount -t ntfs3 -o ro,nosuid,nodev,noexec,umask=022 "$DEV" "$DIR" 2>/dev/null \
      || mount -t ntfs-3g -o ro,nosuid,nodev,noexec,umask=022 "$DEV" "$DIR" 2>/dev/null \
      || rmdir "$DIR" 2>/dev/null
  done
  # pinchos quitados: se suelta su carpeta
  for DIR in "$BASE"/*; do
    [ -d "$DIR" ] || continue
    if mountpoint -q "$DIR"; then
      [ -b "$(findmnt -rn -o SOURCE "$DIR")" ] || umount -l "$DIR" 2>/dev/null
    else
      rmdir "$DIR" 2>/dev/null
    fi
  done
  sleep 3
done
