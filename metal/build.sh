#!/bin/bash
# Mesa freedreno + libdrm for XNU, iOS arm64. Output and log: $RUNNER_TEMP/metal/out
set -euo pipefail
W=$RUNNER_TEMP/metal
mkdir -p "$W/out" "$W/pc"
exec > >(tee "$W/out/build.log") 2>&1
cd "$W"
get() { git init -q "$1"; git -C "$1" fetch -q --depth 1 "$2" "$3"; git -C "$1" checkout -q FETCH_HEAD; }
get mali https://github.com/open-mapple/mapple_gpu_mali "$MALI_REV"
get adreno https://github.com/open-mapple/mapple_gpu_adreno "$ADRENO_REV"
git clone -q --depth 1 --branch mesa-26.2.6 https://gitlab.freedesktop.org/mesa/mesa.git src
for p in mali/mesa/patches/0001-*.patch adreno/mesa/patches/*.patch; do echo "patch $p"; git -C src apply "$W/$p"; done

python3 -m venv venv
venv/bin/pip install -q --disable-pip-version-check meson ninja mako pyyaml packaging
brew list bison >/dev/null 2>&1 || brew install -q bison
brew list pkgconf >/dev/null 2>&1 || brew install -q pkgconf
export PATH="$W/venv/bin:$(brew --prefix bison)/bin:$PATH"
SDK=$(xcrun --sdk iphoneos --show-sdk-path)
echo "SDK $SDK"
cat > pc/libdrm.pc <<EOT
prefix=$W/mali/libdrm-xnu
includedir=\${prefix}/include
libdir=\${prefix}/out

Name: libdrm
Description: libdrm-xnu
Version: 2.4.134
Libs:
Cflags: -I\${includedir} -I\${includedir}/libdrm
EOT
cat > ios.ini <<EOT
[binaries]
c = ['xcrun', '--sdk', 'iphoneos', 'clang']
cpp = ['xcrun', '--sdk', 'iphoneos', 'clang++']
objc = ['xcrun', '--sdk', 'iphoneos', 'clang']
ar = ['xcrun', '--sdk', 'iphoneos', 'ar']
strip = ['xcrun', '--sdk', 'iphoneos', 'strip']
pkg-config = '$(command -v pkg-config)'
[built-in options]
c_args = ['-target', 'arm64-apple-ios16.0', '-isysroot', '$SDK', '-g0']
cpp_args = ['-target', 'arm64-apple-ios16.0', '-isysroot', '$SDK', '-g0']
c_link_args = ['-target', 'arm64-apple-ios16.0', '-isysroot', '$SDK']
cpp_link_args = ['-target', 'arm64-apple-ios16.0', '-isysroot', '$SDK']
[properties]
pkg_config_libdir = ['$W/pc']
needs_exe_wrapper = true
[host_machine]
system = 'darwin'
subsystem = 'ios'
kernel = 'xnu'
cpu_family = 'aarch64'
cpu = 'arm64'
endian = 'little'
EOT
meson setup build src --cross-file ios.ini --buildtype=release -Ddefault_library=static -Db_ndebug=true \
  -Dplatforms= -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dopengl=false -Dgles1=disabled -Dgles2=disabled \
  -Degl=disabled -Dglx=disabled -Dgbm=disabled -Dllvm=disabled -Ddraw-use-llvm=false -Dexpat=disabled -Dxmlconfig=disabled \
  -Dvalgrind=disabled -Dlibunwind=disabled -Dlmsensors=disabled -Dbuild-tests=false -Dtools= -Dvideo-codecs= \
  -Dgallium-va=disabled -Dperfetto=false -Dhtml-docs=disabled -Dzstd=disabled -Dshader-cache=disabled \
  || { tail -120 build/meson-logs/meson-log.txt; exit 1; }
T=$(ninja -C build -t targets all | sed -nE 's/^(src\/[^:]*\.a): .*/\1/p' | grep -vE 'llvmpipe|softpipe' || true)
echo "$T"
ninja -C build -k 0 $T
xcrun --sdk iphoneos libtool -static -o "$W/out/libmesa_freedreno.a" $(cd build && for t in $T; do echo "$W/build/$t"; done)
ls -la "$W/out"
