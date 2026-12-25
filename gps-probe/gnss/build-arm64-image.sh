#!/usr/bin/env bash
# Run against a synced Android 15 AOSP checkout on an x86-64 Linux host.
set -eo pipefail

if [[ $# != 1 ]]; then
    echo "Usage: bash $0 /path/to/android-15-aosp" >&2
    exit 2
fi

if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo "This AOSP build requires an x86-64 Linux host." >&2
    exit 2
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd -- "$1"
if [[ ! -f build/envsetup.sh || ! -f device/generic/goldfish/gnss/GnssHwListener.cpp ]]; then
    echo "Expected a synced AOSP tree for android-15.0.0_r1." >&2
    exit 2
fi

patch_file="$script_dir/android-15-used-in-fix.patch"
if patch --batch --forward --dry-run -p1 < "$patch_file" >/dev/null; then
    patch --batch --forward -p1 < "$patch_file"
elif patch --batch --reverse --dry-run -p1 < "$patch_file" >/dev/null; then
    echo "GNSS patch already applied."
else
    echo "The GNSS patch does not match this checkout." >&2
    exit 1
fi

# AOSP's environment helpers expect to be sourced before lunch and m.
source build/envsetup.sh
lunch sdk_phone64_arm64-trunk_staging-userdebug
m emu_img_zip
