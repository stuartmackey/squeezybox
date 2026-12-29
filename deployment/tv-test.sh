#!/bin/bash
# Run Squeezybox on the Raspberry Pi for testing on a TV, from the development machine.
#
#   deployment/tv-test.sh deploy   copy the app to ~/squeezybox on the Pi and install it
#                                  into a virtual environment there (no system packages)
#   deployment/tv-test.sh start    start the server and open the display full screen
#   deployment/tv-test.sh stop     close the display and stop the server
#   deployment/tv-test.sh status   show what is running
#   deployment/tv-test.sh logs     show the server log
#   deployment/tv-test.sh tunnel   open http://localhost:8090/dev here, tunnelled to the Pi
#   deployment/tv-test.sh remove   stop everything and delete ~/squeezybox from the Pi
#
# Nothing here creates services, changes Samba, GPIO or system configuration. Everything
# lives in ~/squeezybox on the Pi and stops when you run "stop" (or the Pi restarts).

set -euo pipefail

PI="${SQUEEZYBOX_PI:-stuart@192.168.5.73}"
KEY="${SQUEEZYBOX_KEY:-$HOME/.ssh/squeezybox_pi}"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes "$PI")
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

remote() { "${SSH[@]}" "$@"; }

deploy() {
  echo "Copying to $PI:~/squeezybox"
  tar -C "$ROOT" -cz pyproject.toml uv.lock README.md src | remote '
    set -e
    mkdir -p ~/squeezybox && cd ~/squeezybox
    rm -rf src && tar -xz
    [ -d .venv ] || python3 -m venv .venv
    .venv/bin/pip install --quiet --upgrade pip
    .venv/bin/pip install --quiet .
    if [ ! -f config.toml ]; then
      cat > config.toml <<EOF
state_path = "/home/$USER/squeezybox/state.json"
[sonos]
mode = "real"
[input]
devices = ["vc4-hdmi-0"]
ir_devices = ["/dev/lirc0"]
EOF
    fi
    echo "Installed: $(.venv/bin/python -c "import squeezybox, sys; print(sys.version.split()[0])")"
  '
}

start() {
  remote '
    set -e
    cd ~/squeezybox
    export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0
    # Announce the Pi to the TV over HDMI-CEC so the TV remote sends buttons to it.
    # Temporary: the Pi forgets this when it restarts.
    if [ -e /dev/cec0 ] && command -v cec-ctl >/dev/null; then
      cec-ctl -d /dev/cec0 --playback --osd-name Squeezybox >/dev/null 2>&1 &&
        cec-ctl -d /dev/cec0 --active-source phys-addr="$(cec-ctl -d /dev/cec0 | awk "/Physical Address/ {print \$4; exit}")" >/dev/null 2>&1 &&
        echo "Registered with the TV over HDMI-CEC"
    fi
    if [ -f server.pid ] && kill -0 "$(cat server.pid)" 2>/dev/null; then
      echo "Server already running"
    else
      nohup .venv/bin/squeezybox --config config.toml >> server.log 2>&1 &
      echo $! > server.pid
      for i in $(seq 1 60); do
        curl -s -m 1 -o /dev/null http://127.0.0.1:8080/api/state && break
        sleep 1
      done
      echo "Server started"
    fi
    if [ -f chromium.pid ] && kill -0 "$(cat chromium.pid)" 2>/dev/null; then
      echo "Display already open"
    else
      # --password-store=basic stops Chromium waiting on a keyring unlock dialog.
      nohup /usr/lib/chromium/chromium --ozone-platform=wayland --kiosk --no-first-run \
        --password-store=basic --noerrdialogs --disable-session-crashed-bubble \
        --disable-infobars --user-data-dir="$HOME/squeezybox/chromium-profile" \
        http://127.0.0.1:8080/display > chromium.log 2>&1 &
      echo $! > chromium.pid
      echo "Display opened"
    fi
  '
}

stop() {
  remote '
    cd ~/squeezybox 2>/dev/null || exit 0
    for name in chromium server; do
      if [ -f $name.pid ]; then
        kill "$(cat $name.pid)" 2>/dev/null && echo "Stopped $name" || true
        rm -f $name.pid
      fi
    done
  '
}

status() {
  remote '
    cd ~/squeezybox 2>/dev/null || { echo "Not deployed"; exit 0; }
    for name in server chromium; do
      if [ -f $name.pid ] && kill -0 "$(cat $name.pid)" 2>/dev/null; then
        echo "$name: running (pid $(cat $name.pid))"
      else
        echo "$name: stopped"
      fi
    done
  '
}

case "${1:-}" in
  deploy) deploy ;;
  start) start ;;
  stop) stop ;;
  status) status ;;
  logs) remote 'tail -n 60 ~/squeezybox/server.log' ;;
  tunnel)
    echo "Open http://localhost:8090/dev (Ctrl+C to close the tunnel)"
    ssh -i "$KEY" -o IdentitiesOnly=yes -N -L 8090:127.0.0.1:8080 "$PI"
    ;;
  remove) stop; remote 'rm -rf ~/squeezybox && echo "Removed ~/squeezybox"' ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
