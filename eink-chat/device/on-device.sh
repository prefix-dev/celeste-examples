# Runs as root on the device, with the compiled overlay on standard input. Nothing it does is
# written to disk, so a reboot undoes it.
set -eu

overlay=/sys/kernel/config/device-tree/overlays/spi0-0cs
if [ ! -e /dev/spidev0.0 ]; then
    [ -d "$overlay" ] || mkdir "$overlay"
    cat > "$overlay/dtbo"
    if [ "$(cat "$overlay/status")" != applied ]; then
        rmdir "$overlay"
        echo "the kernel refused the SPI overlay; see dmesg" >&2
        exit 1
    fi
    modprobe spidev
    tries=0
    until [ -e /dev/spidev0.0 ]; do
        tries=$((tries + 1))
        if [ "$tries" -gt 50 ]; then
            echo "/dev/spidev0.0 did not appear; see dmesg" >&2
            exit 1
        fi
        sleep 0.1
    done
    # udev sets a new node's owner, so let it finish before changing that.
    udevadm settle
fi

# Applications run without root but in group dialout, which prefix-os gives every one of them.
chgrp dialout /dev/spidev0.0 /dev/gpiochip0
chmod 0660 /dev/spidev0.0 /dev/gpiochip0
ls -l /dev/spidev0.0 /dev/gpiochip0
