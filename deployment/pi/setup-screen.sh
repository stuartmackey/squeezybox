#!/bin/sh
# Screen settings that need administrator rights, for a new Pi. Run by the owner, on the Pi:
#
#   sudo ~/squeezybox/bin/setup-screen.sh tv     for a television
#   ~/squeezybox/bin/setup-screen.sh check       report what is set and what is missing
#   sudo ~/squeezybox/bin/setup-screen.sh undo   take the television setting out again
#
# A television in standby can drop its HDMI connection every few seconds. Each time, the
# desktop rebuilds its screen, which is enough work to start the fan. "tv" tells the Pi to
# treat the connector as always connected: one option in the boot settings, kept until
# "undo", and applied now too. A second argument names another connector (HDMI-A-2).
set -eu

FILE="${SQUEEZYBOX_CMDLINE:-/boot/firmware/cmdline.txt}"
DRM="${SQUEEZYBOX_DRM:-/sys/class/drm}"
CONFIG="${SQUEEZYBOX_CONFIG:-$(dirname "$0")/../config.toml}"
CONNECTOR="${2:-HDMI-A-1}"
OPTION="video=$CONNECTOR:D"
BACKUP="$FILE.before-squeezybox"

fail() { echo "$*" >&2; exit 1; }

# The option for this connector in the boot settings, if there is one.
current() { tr ' ' '\n' < "$FILE" | grep "^video=$CONNECTOR:" || true; }

# Replace the boot settings with the line given, all at once.
write() {
  [ -n "$1" ] || fail "Refusing to write empty boot settings"
  printf '%s\n' "$1" > "$FILE.new"
  sync
  mv "$FILE.new" "$FILE"
  sync
}

# Apply to the running system too, where the connector exists.
force() {
  for status in "$DRM"/card*-"$CONNECTOR"/status; do
    if [ -e "$status" ]; then echo "$1" > "$status"; fi
  done
}

ready() {
  [ -f "$FILE" ] || fail "$FILE not found: is this a Raspberry Pi?"
  [ -w "$FILE" ] || fail "Needs administrator rights: run it with sudo"
  [ "$(grep -c . "$FILE")" = 1 ] || fail "$FILE is not a single line: not changing it"
}

case "${1:-}" in
  tv)
    ready
    found=$(current)
    if [ "$found" = "$OPTION" ]; then
      echo "Already set: $OPTION"
    elif [ -n "$found" ]; then
      fail "$FILE already has \"$found\": not changing it"
    else
      [ -e "$BACKUP" ] || cp "$FILE" "$BACKUP"
      write "$(grep . "$FILE" | sed 's/[[:space:]]*$//') $OPTION"
      echo "Added $OPTION to $FILE (the original is $BACKUP)"
    fi
    force on-digital
    echo "The connection is now always on, and will be after a restart"
    ;;
  undo)
    ready
    if [ "$(current)" = "$OPTION" ]; then
      write "$(grep . "$FILE" | sed "s/ *$OPTION//")"
      echo "Removed $OPTION from $FILE"
    else
      echo "Not set: $OPTION"
    fi
    force detect
    ;;
  check)
    missing=0
    report() { # report OK? TEXT HINT
      if [ "$1" = yes ]; then echo "ok       $2"; else echo "missing  $2: $3"; missing=1; fi
    }
    has() { if command -v "$1" > /dev/null; then echo yes; else echo no; fi; }
    setting() { # a [screen] setting that is not empty
      if [ -f "$CONFIG" ] && sed -n '/^\[screen\]/,/^\[[^s]/p' "$CONFIG" | grep -q "^$1 *= *\"..*\""; then echo yes; else echo no; fi
    }
    found=$([ -f "$FILE" ] && current || true)
    report "$([ -n "$found" ] && echo yes || echo no)" "television always connected ${found:+($found)}" "sudo $0 tv (not needed for a panel)"
    report "$(has wlopm)" "wlopm, to switch the screen off" "sudo apt install wlopm"
    report "$(has cec-ctl)" "cec-ctl, to ask a television whether it is on" "sudo apt install v4l-utils"
    report "$(setting output)" "[screen] output in config.toml" "add output = \"$CONNECTOR\""
    report "$(setting cec_device)" "[screen] cec_device in config.toml" "add cec_device = \"/dev/cec0\" (television only)"
    exit $missing
    ;;
  *) sed -n '2,12p' "$0"; exit 1 ;;
esac
