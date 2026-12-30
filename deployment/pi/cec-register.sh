#!/bin/sh
# Register with the TV over HDMI-CEC as a playback device called Squeezybox.
[ -e /dev/cec0 ] && command -v cec-ctl >/dev/null || exit 0
cec-ctl -d /dev/cec0 --playback --osd-name Squeezybox >/dev/null 2>&1 || exit 0
addr=$(cec-ctl -d /dev/cec0 | awk '/Physical Address/ {print $4; exit}')
cec-ctl -d /dev/cec0 --active-source phys-addr="$addr" >/dev/null 2>&1 || true
