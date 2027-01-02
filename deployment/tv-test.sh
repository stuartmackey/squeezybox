#!/bin/bash
# Deploy and run Squeezybox on the Raspberry Pi, from the development machine.
# The usual command is "update"; "mise run deploy" runs the checks first, then that.
#
#   deployment/tv-test.sh update   deploy, restart the service and check it is serving
#   deployment/tv-test.sh restart  restart the service and check it is serving
#   deployment/tv-test.sh logs-service  show the service log (add -f to follow it)
#
#   deployment/tv-test.sh deploy   copy the app to ~/squeezybox on the Pi and install it
#                                  into a virtual environment there (no system packages)
#   deployment/tv-test.sh start    start the server and open the display full screen
#   deployment/tv-test.sh stop     close the display and stop the server
#   deployment/tv-test.sh status   show what is running
#   deployment/tv-test.sh logs     show the log of a server opened with "start"
#   deployment/tv-test.sh tunnel   open http://localhost:8090/dev here, tunnelled to the Pi
#   deployment/tv-test.sh remove   stop everything and delete ~/squeezybox from the Pi
#   deployment/tv-test.sh install  run as an appliance: a user service for the server and
#                                  the display opened full screen when the desktop starts
#   deployment/tv-test.sh check-screen  report the screen settings a Pi still needs (see
#                                  deployment/pi/setup-screen.sh, run on the Pi by hand)
#   deployment/tv-test.sh uninstall  undo "install" (the app stays in ~/squeezybox)
#
# Nothing here changes system services, Samba, GPIO or system configuration. Everything
# lives in ~/squeezybox and, after "install", ~/.config/systemd/user, ~/.config/autostart
# and ~/.config/labwc/rc.xml (hides the pointer; only if there was no rc.xml already).

set -euo pipefail

PI="${SQUEEZYBOX_PI:-stuart@192.168.5.73}"
KEY="${SQUEEZYBOX_KEY:-$HOME/.ssh/squeezybox_pi}"
SSH=(ssh -i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes "$PI")
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

remote() { "${SSH[@]}" "$@"; }

deploy() {
  echo "Copying to $PI:~/squeezybox"
  tar -C "$ROOT" -cz pyproject.toml uv.lock README.md src deployment/requirements.txt deployment/pi | remote '
    set -e
    mkdir -p ~/squeezybox && cd ~/squeezybox
    rm -rf src deployment && tar -xz
    mkdir -p bin && cp deployment/pi/*.sh bin/ && chmod +x bin/*.sh
    [ -d .venv ] || python3 -m venv .venv
    .venv/bin/pip install --quiet --upgrade pip
    # Exact, hash-checked versions from uv.lock, then the app itself.
    .venv/bin/pip install --quiet --require-hashes -r deployment/requirements.txt
    .venv/bin/pip install --quiet --no-deps --force-reinstall .
    if [ ! -f config.toml ]; then
      cat > config.toml <<EOF
state_path = "/home/$USER/squeezybox/state.json"
[sonos]
mode = "real"
[input]
devices = ["vc4-hdmi-0"]
ir_devices = ["/dev/lirc0"]
[screen]
output = "HDMI-A-1"
cec_device = "/dev/cec0"
EOF
    fi
    echo "Installed: $(.venv/bin/python -c "import squeezybox, sys; print(sys.version.split()[0])")"
  '
}

restart_service() {
  remote '
    if ! systemctl --user is-enabled --quiet squeezybox.service 2>/dev/null; then
      echo "The service is not installed on the Pi: use \"install\", or \"stop\" then \"start\"" >&2
      exit 1
    fi
    systemctl --user restart squeezybox.service || exit 1
    for i in $(seq 1 60); do
      if curl -sf -m 1 -o /dev/null http://127.0.0.1:8080/api/state &&
        systemctl --user is-active --quiet squeezybox.service; then
        echo "Restarted: the service is active and serving"
        exit 0
      fi
      sleep 1
    done
    echo "The service is not responding after restarting. Its log:" >&2
    journalctl --user -u squeezybox -n 30 --no-pager >&2
    exit 1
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
    if systemctl --user is-enabled --quiet squeezybox.service 2>/dev/null; then
      echo "service: $(systemctl --user is-active squeezybox.service)"
      pgrep -f "[s]queezybox/chromium-profile" >/dev/null && echo "display: open" || echo "display: closed"
      exit 0
    fi
    for name in server chromium; do
      if [ -f $name.pid ] && kill -0 "$(cat $name.pid)" 2>/dev/null; then
        echo "$name: running (pid $(cat $name.pid))"
      else
        echo "$name: stopped"
      fi
    done
  '
}

install_service() {
  remote '
    set -e
    cd ~/squeezybox
    # Stop a copy started by "start", so the service owns the server from now on.
    for name in chromium server; do
      [ -f $name.pid ] && kill "$(cat $name.pid)" 2>/dev/null || true
      rm -f $name.pid
    done
    mkdir -p ~/.config/systemd/user ~/.config/autostart ~/.config/labwc
    cp deployment/pi/squeezybox.service ~/.config/systemd/user/
    cp deployment/pi/squeezybox-kiosk.desktop ~/.config/autostart/
    # Hide the pointer over the display. Never replace an rc.xml that is not ours.
    if [ ! -f ~/.config/labwc/rc.xml ] || grep -q "Installed by Squeezybox" ~/.config/labwc/rc.xml; then
      cp deployment/pi/labwc-rc.xml ~/.config/labwc/rc.xml
      pkill -HUP -x -u "$(id -u)" labwc || true  # reload labwc settings
    else
      echo "~/.config/labwc/rc.xml exists already, so the pointer is not hidden"
    fi
    systemctl --user daemon-reload
    systemctl --user enable --now squeezybox.service
    sleep 2
    systemctl --user is-active squeezybox.service
    # Open the display now too, as the desktop is already running.
    export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0
    if ! pgrep -f "squeezybox/chromium-profile" >/dev/null; then
      setsid -f "$HOME/squeezybox/bin/kiosk.sh" > "$HOME/squeezybox/kiosk.log" 2>&1 < /dev/null
    fi
    echo "Installed: starts with the desktop from now on"
  '
}

uninstall_service() {
  remote '
    systemctl --user disable --now squeezybox.service 2>/dev/null
    rm -f ~/.config/systemd/user/squeezybox.service ~/.config/autostart/squeezybox-kiosk.desktop
    if grep -qs "Installed by Squeezybox" ~/.config/labwc/rc.xml; then
      rm -f ~/.config/labwc/rc.xml
      pkill -HUP -x -u "$(id -u)" labwc || true
    fi
    systemctl --user daemon-reload
    pkill -f "squeezybox/bin/kiosk.sh" 2>/dev/null
    pkill -f "squeezybox/chromium-profile" 2>/dev/null
    echo "Uninstalled: nothing starts automatically now"
  '
}

case "${1:-}" in
  update) deploy; restart_service ;;
  restart) restart_service ;;
  deploy) deploy ;;
  start) start ;;
  stop) stop ;;
  status) status ;;
  logs) remote 'tail -n 60 ~/squeezybox/server.log' ;;
  tunnel)
    echo "Open http://localhost:8090/dev (Ctrl+C to close the tunnel)"
    ssh -i "$KEY" -o IdentitiesOnly=yes -N -L 8090:127.0.0.1:8080 "$PI"
    ;;
  install) install_service ;;
  check-screen) remote '~/squeezybox/bin/setup-screen.sh check' ;;
  uninstall) uninstall_service ;;
  logs-service)
    if [ "${2:-}" = "-f" ]; then
      remote 'journalctl --user -u squeezybox -n 60 -f'
    else
      remote 'journalctl --user -u squeezybox -n 60 --no-pager'
    fi
    ;;
  remove) uninstall_service; stop; remote 'rm -rf ~/squeezybox && echo "Removed ~/squeezybox"' ;;
  *) sed -n '2,25p' "$0"; exit 1 ;;
esac
