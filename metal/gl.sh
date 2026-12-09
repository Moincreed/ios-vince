#!/bin/bash
# The OpenGL ES driver for CoreAnimation: NegroniGL (Mesa freedreno + an EAGL layer for iOS 16.7.16) from
# https://github.com/akshaynexus/iOSPlus10 (MIT), pointed at this kernel's VinceGPU service and the Adreno 506.
set -euo pipefail
W=$RUNNER_TEMP/gl
mkdir -p "$W/out"
exec > "$W/out/build.log" 2>&1
set -x
get() { git init -q "$1"; git -C "$1" fetch -q --depth 1 "$2" "$3"; git -C "$1" checkout -q FETCH_HEAD; }
get "$W/p10" https://github.com/akshaynexus/iOSPlus10 "$P10_REV"
get "$W/p10/external/hackios-xnu-userland" https://github.com/oosexgang/hackios-xnu-userland.git "$HACKIOS_REV"
cd "$W/p10"
export DOCKER_CONFIG=$W/docker
mkdir -p "$W/docker" && echo "{}" > "$W/docker/config.json"
brew list bison >/dev/null 2>&1 || brew install -q bison
N=userland/negronigl
sed -i '' 's/"RedwoodGPU"/"VinceGPU"/; s/^#define NGL_ABI_AUTO_FIRST .*/#define NGL_ABI_AUTO_FIRST NGL_ABI_MSM_STRUCT/' $N/drm/ngl_abi.h
sed -i '' 's/"FD730"/"FD506"/' $N/negronigl.c
grep -q '"VinceGPU"' $N/drm/ngl_abi.h
grep -q '"FD506"' $N/negronigl.c
sh scripts/gpu/mesa-fetch.sh
python3 "$GITHUB_WORKSPACE/metal/gl_edit.py"
sh scripts/gpu/build.sh
for f in negronigl.dylib ngl_test; do xcrun strip -x out/gpu/$f; codesign -s - -f out/gpu/$f; done
cp out/gpu/negronigl.dylib out/gpu/ngl_test out/gpu/NegroniGL.bundle/NegroniGL out/gpu/NegroniGL.bundle/Info.plist "$W/out/"
cp out/gpu/mesa-*/src/gallium/drivers/freedreno/freedreno_resource.c "$W/out/" || true
# Safari's settings library (metal/gl_safari.m): Media Source Extensions on, as on iPads
xcrun -sdk iphoneos clang -arch arm64 -miphoneos-version-min=16.0 -dynamiclib -O2 -Wall -framework Foundation \
  -framework WebKit -install_name /usr/lib/vincesafari.dylib -o "$W/out/vincesafari.dylib" "$GITHUB_WORKSPACE/metal/gl_safari.m"
codesign -s - -f "$W/out/vincesafari.dylib"
