#!/bin/bash
# box.sh STAGE VENV command...
# A computer of its own for the recordings: an empty home, no real screen, no
# input devices, no microphone, no session bus, no network. STAGE is a folder
# for everything that is written, VENV one with Hyprfall's dependencies.
set -e
repo=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$1/out"
stage=$(realpath "$1") venv=$(realpath "$2")
shift 2
python=$(dirname "$(dirname "$(dirname "$(realpath "$venv/bin/python")")")")  # where uv keeps them
fresh=$(mktemp -d "$stage/run-XXXXXX")  # nothing is left over from the last time
mkdir -p -m 700 "$fresh/run" "$fresh/home"
echo "demo:x:1000:1000:Demo:/home/demo:/bin/bash" > "$fresh/passwd"
echo "demo:x:1000:" > "$fresh/group"
exec bwrap --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 --symlink usr/bin /sbin \
  --dir /etc --ro-bind "$fresh/passwd" /etc/passwd --ro-bind "$fresh/group" /etc/group --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/ld.so.cache /etc/ld.so.cache --ro-bind-try /etc/dbus-1 /etc/dbus-1 \
  --ro-bind-try /etc/glvnd /etc/glvnd --ro-bind-try /etc/machine-id /etc/machine-id \
  --proc /proc --dev /dev --dev-bind /dev/dri/renderD128 /dev/dri/renderD128 --ro-bind /sys /sys --tmpfs /tmp \
  --tmpfs /run --bind "$fresh/run" /run/user/1000 --bind "$fresh/home" /home/demo \
  --ro-bind "$repo" /work --ro-bind "$python" "$python" --ro-bind "$venv" /venv --bind "$stage" /stage \
  --unshare-all --uid 1000 --gid 1000 --die-with-parent --new-session --clearenv \
  --setenv HOME /home/demo --setenv PATH /venv/bin:/usr/bin --setenv XDG_RUNTIME_DIR /run/user/1000 --setenv LANG en_US.UTF-8 \
  --setenv USER demo --setenv XDG_SESSION_TYPE wayland --setenv PYTHONPATH /work/src:/work/tests \
  --setenv PYTHONDONTWRITEBYTECODE 1 --setenv HYPRLAND_NO_SD_NOTIFY 1 --setenv HYPRLAND_NO_CRASHREPORTER 1 \
  --chdir /stage "$@"
