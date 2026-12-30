#!/bin/sh
# Build a project-local wlroots mapping repair and copy its labwc consumer.
set -eu

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
for tool in curl sha256sum tar patch meson ninja pkg-config patchelf labwc; do
    command -v "$tool" >/dev/null || { echo "Missing runtime build tool: $tool" >&2; exit 1; }
done
if [ -e "$1" ]; then
    echo "Output directory already exists: $1" >&2
    exit 1
fi
repository=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
compositor=$(command -v labwc)
case "$(patchelf --print-needed "$compositor")" in
    *libwlroots-0.20.so*)
        abi=0.20; version=0.20.2
        checksum=80c567d2ed4efb2cfa6b077f22c7a710d9c78ba4e185a75e8694001114af0733 ;;
    *libwlroots-0.19.so*)
        abi=0.19; version=0.19.3
        checksum=5d02693175e5afd9af5f10e3e4976d6e9249dc39a90eb17d23fa5f54b125ccc5 ;;
    *) echo "Unsupported labwc library ABI" >&2; exit 1 ;;
esac
installed=$(pkg-config --modversion "wlroots-$abi")
if [ "$abi" = 0.20 ] && [ "$(printf '%s\n' 0.20.3 "$installed" | sort -V | head -1)" = 0.20.3 ]; then
    echo "wlroots $installed already has this fix; no repair is needed" >&2
    exit 1
fi
if [ "$installed" != "$version" ]; then
    echo "This repair requires the wlroots $version development package" >&2
    exit 1
fi
mkdir -p -- "$1"
output=$(CDPATH= cd -- "$1" && pwd)
archive="$output/wlroots-$version.tar.gz"
# The published release file. GitLab makes /archive/ files on request, and their bytes can change.
curl --fail --location --output "$archive" \
    "https://gitlab.freedesktop.org/wlroots/wlroots/-/releases/$version/downloads/wlroots-$version.tar.gz"
printf '%s  %s\n' "$checksum" "$archive" | sha256sum --check -
tar -xzf "$archive" -C "$output"
patch --fuzz=0 -d "$output/wlroots-$version" -p1 < "$repository/runtime/patches/wlroots-map-at-associate.patch"
meson setup "$output/build" "$output/wlroots-$version" \
    --prefix="$output/install" --libdir=lib --buildtype=release \
    -Dexamples=false -Dxwayland=enabled
meson compile -C "$output/build"
meson install -C "$output/build"
mkdir "$output/install/bin"
cp -- "$compositor" "$output/install/bin/labwc"
# Limit the repaired library to this copied compositor; do not change the host loader.
old_rpath=$(patchelf --print-rpath "$output/install/bin/labwc")
patchelf --set-rpath "\$ORIGIN/../lib${old_rpath:+:$old_rpath}" "$output/install/bin/labwc"
# Lets `agent-desktop doctor` recognise the repaired library beside this labwc.
printf 'wlroots %s with %s\n' "$version" "$(sha256sum < "$repository/runtime/patches/wlroots-map-at-associate.patch" | cut -d' ' -f1)" \
    > "$output/install/lib/agent-desktop-xwayland-repair"
printf 'Private runtime: %s/install/bin/labwc\n' "$output"
