# Task: desktop-free display on its own device

## Objective

Run the display as a small dedicated appliance with no desktop, ideally on a Raspberry Pi
Zero, so it can sit wherever suits it. The Pi 4 keeps the heavier work and can move.

| Pi 4 | Display device |
|---|---|
| Squeezybox server | Screen, showing the server's `/display` page |
| Music share (Samba) | Infrared receiver and TV remote, through `squeezybox-inputs` |
| Autodarts | Volume knob, later |

Autodarts and the display will not share a device. The owner believes the spare board is a
Zero W (ARMv6, one core, 512 MB); the name printed on the board settles it. A Zero 2 W is
the same size and is the next choice. A Pi 4 is the fallback display device.

## Status

| Phase | State |
|---|---|
| 1. Separate the inputs from the server | Built; tested with a recorded remote on the development machine, not on hardware |
| 2. Zero trial | Not started: needs a spare microSD card, a mini HDMI adapter and a power supply |
| 3. Choose the browser and device | Waits for phase 2 |
| 4. Install and start-up | Waits for phase 3 |

## What is known (1 January 2027)

Read from the Pi 4, which runs Raspberry Pi OS (Debian 13, 64-bit) with the labwc desktop:

| Part | Memory |
|---|---|
| Chromium, on the 4K television | 515 MB |
| labwc | 119 MB |
| Taskbar, file manager, remote screen and desktop helpers | about 270 MB |
| Squeezybox server | 70 MB |
| Available | 6.4 of 7.8 GB |

The Pi 4 is not short of memory and starts in 22 seconds, so dropping its desktop is worth
it for simplicity only. Screen sharing through Raspberry Pi Connect uses the desktop and
would probably stop.

Packages listed in the repositories (listed is not the same as working):

| | Zero W (Raspbian, ARMv6) | Zero 2 W and Pi 4 (64-bit) |
|---|---|---|
| WPE WebKit with Cog | 2.48.1, 0.18.4 | 2.48.3, 0.18.4 |
| Cage | 0.3.1 | 0.3.1 |
| Chromium | Listed for 32-bit, but not expected to run on ARMv6 | 156 |

Unverified: whether the packaged Cog can draw straight to the screen (DRM) without a
compositor, and how fast any of this is on a Zero.

The frame rates in `architecture.md` are not a baseline: they were taken at 1920 x 515,
before the display was redesigned, and the television's 30 Hz hides differences.

## Phase 1: separate the inputs

Done in `inputs/remote.py`; see "Display and server on separate devices" in
`architecture.md` and "Remote control on a different device" in the README. The server can
still read its own receivers, so one Pi doing everything works as before.

## Phase 2: Zero trial

The Zero is connected to the television, whose remote is the input for now: there is no
spare infrared receiver yet. An evening's work on a spare card. Nothing on the Pi 4 changes. The Cog options below are
from its documentation and have not been tried here: check them with `cog --help`.

1. With Raspberry Pi Imager, write Raspberry Pi OS Lite (32-bit for a Zero W, 64-bit for a
   Zero 2 W). Set the user name, Wi-Fi and SSH there. The Zero W only has 2.4 GHz Wi-Fi.
2. On the Zero, confirm the model and install Cog:

   ```sh
   cat /proc/device-tree/model; uname -m
   sudo apt update && sudo apt install cog v4l-utils   # v4l-utils has cec-ctl, for the TV remote
   ```

3. Copy the browser files from the development machine, to test without the network:

   ```sh
   scp -r src USER@ZERO:squeezybox-src
   ```

4. On the Zero, serve them and run the frame rate test for 20 seconds. The result appears
   in `fps.log` as a line with `/fps-report?`, about 30 seconds after the page opens (longer
   if it is slow to load):

   ```sh
   cd ~/squeezybox-src/squeezybox
   python3 -m http.server 8000 --bind 127.0.0.1 2> ~/fps.log &
   cog --platform=drm "http://127.0.0.1:8000/static/display.html?demo=artwork&fps=20"
   grep fps-report ~/fps.log
   ```

   Repeat with `demo=classic` and `demo=menu`. Check that `renderer` names the graphics chip
   (VC4), not software (llvmpipe).
5. While each runs, from a second SSH session: `free -m`, `top`, `vcgencmd measure_temp` and
   `vcgencmd get_throttled`.
6. Open the real display, and use `/dev` on another computer to move through menus, scroll
   long titles and change tracks. Changing tracks affects the music that is playing:

   ```sh
   cog --platform=drm http://PI4_ADDRESS:8080/display
   ```

7. Try the television's remote, which arrives over HDMI-CEC. Select the Zero's input on the
   television, then, from `~/squeezybox-src`, announce the Zero and find its input device:

   ```sh
   cec-ctl -d /dev/cec0 --playback --osd-name "Squeezybox Zero"
   cec-ctl -d /dev/cec0 | grep "Physical Address"
   cec-ctl -d /dev/cec0 --active-source phys-addr=ADDRESS_FROM_ABOVE
   grep . /sys/class/input/event*/device/name
   ```

   The Pi 4's device is called `vc4-hdmi-0`. A Zero has one HDMI port, so its name may
   differ: put whatever is listed in `config.toml` there, then start the input program:

   ```toml
   [input]
   server = "http://PI4_ADDRESS:8080"
   devices = ["vc4-hdmi"]
   ```

   ```sh
   PYTHONPATH=. python3 -m squeezybox.inputs --config config.toml
   ```

   Try the arrows, OK (a tap plays, a hold adds to the queue) and Back. The television keeps
   its volume and channel buttons, so Up and Down change the volume on Now Playing.

   If the Pi 4 is still connected to the same television, do not restart its server during
   the trial: on starting, it announces itself and can switch the television back to it.
8. Leave it running overnight, then check memory again. Turn the Wi-Fi off and on once and
   see whether the page reconnects.

If Cog cannot use the screen directly, try it inside Cage before giving up on WPE.

### Deciding

| Result at 1920 x 480 | Next step |
|---|---|
| About 30 frames a second, few over 50 ms, memory to spare | Use this board |
| Mostly smooth, but glow or scrolling stutters | Try a lighter display setting and test again |
| Slow throughout, or Cog will not run | Get a Zero 2 W and repeat |
| A Zero 2 W fails too | Pi 4 as the display device, Chromium with Cage |

The display will not be rewritten as a separate program to suit the Zero W: that means
keeping two versions, to avoid buying a small board.

## Phase 4: install and start-up

- Roles for the installer: server, display, or both. Both stays the default.
- Display role: the browser and `squeezybox-inputs` as systemd services on Raspberry Pi OS
  Lite, started without a login, restarted on failure, with useful logs.
- The server's address set in one place; the page waits for the server at start-up and
  reconnects after a network fault.
- No visible pointer. Today that relies on labwc, and the server starts only after login.
- Screen resolution and rotation, as some panels are natively portrait.
- HDMI-CEC registration (`cec-register.sh`) moves to the device with the screen.
- No root beyond what installing needs; browser security stays on. SSH keeps working.
- The present desktop deployment stays available.

## Needs the owner's approval each time

`AGENTS.md` forbids changing the Pi 4's services, Samba, music files, GPIO or operating
system. Nothing in phases 1 and 2 does. Ask first before:

- installing packages on the Pi 4 or changing what it starts
- stopping its desktop, even for a test
- starting it from another card, which takes the music share offline
- turning off its own infrared receiver once the remote is read elsewhere

## Not part of this task

- Passwords. Anyone on the home network can control Squeezybox, as now.
- Splitting the code into separate projects, or moving menus and logic to the display.
- Rotary encoder support, beyond keeping `squeezybox-inputs` ready for it.
- Chromium on minimal X11, unless every option above fails.

## Done when

- The display runs on its own device with no desktop, looking and working as it does now.
- It starts by itself, and recovers from a crash, a server restart and a network fault.
- The remote works from that device, and a press made while disconnected never acts later.
- Memory, processor use, frame rate, start-up time and temperature are measured and recorded
  in `architecture.md`, with the steps to repeat them.
- Installing it is one documented command, and the present deployment still works.
