# Turns on SPI on the device named by the first argument, by running on-device.sh there as root.
set -eu
cd "$(dirname "$0")"

dtc -q -@ -I dts -O dtb -o spi0-0cs.dtbo spi0-0cs.dts
celeste device shell -T --device "$1" -- sh -c "$(cat on-device.sh)" < spi0-0cs.dtbo
