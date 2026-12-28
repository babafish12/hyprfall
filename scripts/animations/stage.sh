#!/bin/bash
# Inside the box: a virtual monitor, Hyprland on it, DMS with Hyprfall in its
# bar and the made-up window. Then stage.sh SCENE... plays and records.
here=/work/scripts/animations
until_there() { for _ in $(seq 100); do compgen -G "$1" > /dev/null && return; sleep .1; done; echo "no $1" >&2; exit 1; }

# Hyprland needs something to be shown on; KWin can do without a screen.
kwin_wayland --virtual --width 1280 --height 640 --socket wayland-kwin --no-lockscreen > out/kwin.log 2>&1 &
until_there /run/user/1000/wayland-kwin
WAYLAND_DISPLAY=wayland-kwin Hyprland -c $here/hyprland.lua > out/hyprland.log 2>&1 &
until_there '/run/user/1000/hypr/*/.socket.sock'
sleep 1
export HYPRLAND_INSTANCE_SIGNATURE=$(ls /run/user/1000/hypr | head -1)
export WAYLAND_DISPLAY=$(ls /run/user/1000 | grep -E '^wayland-[0-9]+$' | head -1) XDG_CURRENT_DESKTOP=Hyprland

config=$HOME/.config/DankMaterialShell
mkdir -p "$config" "$HOME/.config/hyprfall"
cp $here/dms.json "$config/settings.json"
version=$(dms version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' | head -1)
touch "$config/.firstlaunch" "$config/.changelog-$version"  # no greeting in the picture
magick -size 1280x640 xc:'#26324a' "$HOME/wall.png"
dms run > out/dms.log 2>&1 &
for _ in $(seq 100); do dms ipc call plugins list > /dev/null 2>&1 && break; sleep .2; done
python -m freefall.cli bar install || exit 1
/usr/bin/python3 $here/window.py > out/window.log 2>&1 &
dms ipc call wallpaper set "$HOME/wall.png" > /dev/null
hyprctl dismissnotify > /dev/null
sleep 3
python $here/scenes.py "$@"
