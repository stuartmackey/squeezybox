#!/bin/sh
# Show the Squeezybox display full screen, started with the desktop. Waits for the
# server, and reopens Chromium if it ever closes.
URL=http://127.0.0.1:8080/display
until curl -s -m 2 -o /dev/null "$URL"; do sleep 2; done
while true; do
  # --password-store=basic stops Chromium waiting on a keyring unlock dialog.
  /usr/lib/chromium/chromium --ozone-platform=wayland --kiosk --no-first-run \
    --password-store=basic --noerrdialogs --disable-session-crashed-bubble \
    --disable-infobars --disable-features=Translate \
    --user-data-dir="$HOME/squeezybox/chromium-profile" "$URL"
  sleep 3
done
