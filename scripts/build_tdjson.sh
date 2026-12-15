#!/usr/bin/env bash
# 从 SHA-256 锁定的上游源码包静态构建 OpenSSL 3.5.9、zlib 1.4 与 TDLib 1.8.72 (tdjson)，
# 并将处理后的共享库安装至 solen_tdjson/_lib/。
# 用法：bash scripts/build_tdjson.sh [工作目录]
set -euo pipefail

OPENSSL_VERSION="3.5.9"
OPENSSL_URL="https://github.com/openssl/openssl/releases/download/openssl-${OPENSSL_VERSION}/openssl-${OPENSSL_VERSION}.tar.gz"
OPENSSL_SHA256="603f5602e2eef00d77fbd429d34dcd5822bb301757a1bc9cdb24c670f1eb859a"

ZLIB_VERSION="1.4"
ZLIB_URL="https://github.com/madler/zlib/releases/download/v${ZLIB_VERSION}/zlib-${ZLIB_VERSION}.tar.gz"
ZLIB_SHA256="02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584"

TDLIB_VERSION="1.8.72"
TDLIB_COMMIT="ba53e6aefe05047ca11c476bfad519c5d580e7d5"
TDLIB_URL="https://github.com/tdlib/td/archive/${TDLIB_COMMIT}.tar.gz"
TDLIB_SHA256="5f0ef198035fc81643201d31885194f5bc12fc68a955242887fd81bce249d14c"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${1:-${ROOT}/work}"
[[ "${WORK}" == /* ]] || WORK="${PWD}/${WORK}"
PREFIX="${WORK}/deps"
OUT_DIR="${ROOT}/solen_tdjson/_lib"

case "$(uname -s)" in
  Darwin) PLATFORM="macos" ;;
  Linux) PLATFORM="linux" ;;
  MINGW* | MSYS*) PLATFORM="windows" ;;
  *) echo "Unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac
ARCH="$(uname -m)"

# 清除可能污染头文件与库搜索路径的环境变量，确保仅使用本脚本构建的 OpenSSL 与 zlib。
unset CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH LIBRARY_PATH \
  CMAKE_PREFIX_PATH CMAKE_INCLUDE_PATH CMAKE_LIBRARY_PATH \
  OPENSSL_ROOT_DIR OPENSSL_DIR OPENSSL_CONF ZLIB_ROOT

if [[ "${PLATFORM}" == "macos" ]]; then
  export MACOSX_DEPLOYMENT_TARGET="11.0"
fi

cmake_path() {
  if [[ "${PLATFORM}" == "windows" ]]; then
    cygpath -m "$1"
  else
    printf '%s' "$1"
  fi
}

win_path() {
  if [[ "${PLATFORM}" == "windows" ]]; then
    cygpath -w "$1"
  else
    printf '%s' "$1"
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

fetch() {
  local name="$1" url="$2" expected="$3"
  local dst="${WORK}/downloads/${name}"
  mkdir -p "${WORK}/downloads"
  if [[ ! -f "${dst}" ]] || [[ "$(sha256_of "${dst}")" != "${expected}" ]]; then
    echo "Downloading ${name}..."
    curl --fail --location --retry 3 --silent --show-error -o "${dst}.part" "${url}"
    mv "${dst}.part" "${dst}"
  fi
  local actual
  actual="$(sha256_of "${dst}")"
  if [[ "${actual}" != "${expected}" ]]; then
    echo "SHA-256 mismatch for ${name}: expected ${expected}, got ${actual}" >&2
    exit 1
  fi
  echo "Verified ${name} (${actual})"
}

verify_cmake_cache() {
  local cache_file="$1" key_regex="$2" expected_path="$3"
  local expected ignore_case=0
  expected="$(cmake_path "${expected_path}")"
  if [[ "${PLATFORM}" == "windows" ]]; then
    ignore_case=1
  fi
  if ! awk -v key_re="^(${key_regex}):[^=]+$" -v want="${expected}" -v ic="${ignore_case}" '
    {
      eq = index($0, "=")
      if (eq == 0) next
      lhs = substr($0, 1, eq - 1)
      rhs = substr($0, eq + 1)
      if (lhs ~ key_re) {
        if (ic == 1 ? (tolower(rhs) == tolower(want)) : (rhs == want)) {
          found = 1
          exit 0
        }
      }
    }
    END { exit(found ? 0 : 1) }
  ' "${cache_file}"; then
    echo "CMakeCache verification failed for ${key_regex}: expected ${expected}" >&2
    grep -E "^(${key_regex}):" "${cache_file}" >&2 || true
    exit 1
  fi
}

mkdir -p "${WORK}" "${OUT_DIR}"
fetch "openssl-${OPENSSL_VERSION}.tar.gz" "${OPENSSL_URL}" "${OPENSSL_SHA256}"
fetch "zlib-${ZLIB_VERSION}.tar.gz" "${ZLIB_URL}" "${ZLIB_SHA256}"
fetch "td-${TDLIB_COMMIT}.tar.gz" "${TDLIB_URL}" "${TDLIB_SHA256}"

rm -rf -- \
  "${PREFIX}" \
  "${WORK}/openssl-${OPENSSL_VERSION}" \
  "${WORK}/zlib-${ZLIB_VERSION}" \
  "${WORK}/zlib-build" \
  "${WORK}/td-${TDLIB_COMMIT}" \
  "${WORK}/td-build"

tar -xzf "${WORK}/downloads/openssl-${OPENSSL_VERSION}.tar.gz" -C "${WORK}"
tar -xzf "${WORK}/downloads/zlib-${ZLIB_VERSION}.tar.gz" -C "${WORK}"
tar -xzf "${WORK}/downloads/td-${TDLIB_COMMIT}.tar.gz" -C "${WORK}"
mkdir -p "${PREFIX}"

JOBS="$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN || echo 2)"
if [[ "${PLATFORM}" == "macos" ]]; then
  TD_JOBS=$(( JOBS < 2 ? JOBS : 2 ))
else
  TD_JOBS=$(( JOBS < 4 ? JOBS : 4 ))
fi

echo "=== [1/3] Building OpenSSL ${OPENSSL_VERSION} (${PLATFORM}-${ARCH}) ==="
OPENSSL_PREFIX="$(win_path "${PREFIX}")"
OPENSSL_DIR_PATH="$(win_path "${PREFIX}/ssl")"
openssl_flags=(
  no-shared
  no-tests
  no-docs
  no-apps
  no-autoload-config
  "--prefix=${OPENSSL_PREFIX}"
  "--openssldir=${OPENSSL_DIR_PATH}"
  "--libdir=lib"
)

case "${PLATFORM}-${ARCH}" in
  macos-arm64)
    openssl_target="darwin64-arm64-cc"
    openssl_flags+=(-fPIC)
    ;;
  linux-x86_64)
    openssl_target="linux-x86_64"
    openssl_flags+=(-fPIC)
    ;;
  windows-x86_64)
    openssl_target="VC-WIN64A"
    openssl_flags+=(no-asm)
    if [[ "$(perl -e 'print $^O')" != "MSWin32" ]]; then
      echo "Windows OpenSSL build requires native Win32 Perl (Strawberry Perl), found: $(command -v perl)" >&2
      exit 1
    fi
    ;;
  *)
    echo "Unsupported platform/arch: ${PLATFORM}-${ARCH}" >&2
    exit 1
    ;;
esac

(
  cd "${WORK}/openssl-${OPENSSL_VERSION}"
  perl Configure "${openssl_target}" "${openssl_flags[@]}"
  if [[ "${PLATFORM}" == "windows" ]]; then
    nmake
    nmake install_sw
  else
    make -j"${JOBS}"
    make install_sw
  fi
)

if [[ "${PLATFORM}" == "windows" ]]; then
  test -f "${PREFIX}/lib/libssl.lib"
  test -f "${PREFIX}/lib/libcrypto.lib"
else
  test -f "${PREFIX}/lib/libssl.a"
  test -f "${PREFIX}/lib/libcrypto.a"
fi

echo "=== [2/3] Building zlib ${ZLIB_VERSION} (${PLATFORM}-${ARCH}) ==="
PREFIX_CMAKE="$(cmake_path "${PREFIX}")"
zlib_cmake_flags=(
  -G Ninja
  -DCMAKE_BUILD_TYPE=Release
  "-DCMAKE_INSTALL_PREFIX=${PREFIX_CMAKE}"
  -DCMAKE_INSTALL_LIBDIR=lib
  -DCMAKE_POSITION_INDEPENDENT_CODE=ON
  -DZLIB_BUILD_TESTING=OFF
  -DZLIB_BUILD_SHARED=OFF
  -DZLIB_BUILD_STATIC=ON
)
if [[ "${PLATFORM}" == "macos" ]]; then
  zlib_cmake_flags+=(
    -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0
    -DCMAKE_OSX_ARCHITECTURES=arm64
  )
fi

cmake -S "${WORK}/zlib-${ZLIB_VERSION}" -B "${WORK}/zlib-build" "${zlib_cmake_flags[@]}"
cmake --build "${WORK}/zlib-build" --parallel "${JOBS}"
cmake --install "${WORK}/zlib-build"

if [[ "${PLATFORM}" == "windows" ]]; then
  ZLIB_LIB="${PREFIX}/lib/libzs.lib"
else
  ZLIB_LIB="${PREFIX}/lib/libz.a"
fi
if [[ ! -f "${ZLIB_LIB}" ]]; then
  echo "Expected static zlib library not found: ${ZLIB_LIB}" >&2
  ls -la "${PREFIX}/lib" >&2
  exit 1
fi
ZLIB_LIB_CMAKE="$(cmake_path "${ZLIB_LIB}")"

echo "=== [3/3] Building TDLib ${TDLIB_VERSION} tdjson (${PLATFORM}-${ARCH}, jobs=${TD_JOBS}) ==="
GPERF_EXE="$(cmake_path "$(command -v gperf)")"
td_cmake_flags=(
  -G Ninja
  -DCMAKE_BUILD_TYPE=Release
  "-DTD_GIT_COMMIT_HASH=${TDLIB_COMMIT}"
  -DTD_ENABLE_JNI=OFF
  -DTD_ENABLE_DOTNET=OFF
  -DTD_ENABLE_LTO=OFF
  "-DOPENSSL_ROOT_DIR=${PREFIX_CMAKE}"
  -DOPENSSL_USE_STATIC_LIBS=TRUE
  "-DZLIB_ROOT=${PREFIX_CMAKE}"
  -DZLIB_USE_STATIC_LIBS=ON
  "-DZLIB_INCLUDE_DIR=${PREFIX_CMAKE}/include"
  "-DZLIB_LIBRARY=${ZLIB_LIB_CMAKE}"
  "-DGPERF_EXECUTABLE=${GPERF_EXE}"
)

if [[ "${PLATFORM}" == "macos" ]]; then
  td_cmake_flags+=(
    -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0
    -DCMAKE_OSX_ARCHITECTURES=arm64
  )
elif [[ "${PLATFORM}" == "linux" ]]; then
  td_cmake_flags+=(
    "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,--exclude-libs,ALL"
  )
elif [[ "${PLATFORM}" == "windows" ]]; then
  win_std_libs="kernel32.lib user32.lib gdi32.lib winspool.lib shell32.lib ole32.lib oleaut32.lib uuid.lib comdlg32.lib advapi32.lib ws2_32.lib crypt32.lib bcrypt.lib"
  td_cmake_flags+=(
    "-DCMAKE_C_STANDARD_LIBRARIES=${win_std_libs}"
    "-DCMAKE_CXX_STANDARD_LIBRARIES=${win_std_libs}"
  )
fi

cmake -S "${WORK}/td-${TDLIB_COMMIT}" -B "${WORK}/td-build" "${td_cmake_flags[@]}"

CACHE_LF="${WORK}/td-build/CMakeCache.lf.txt"
tr -d '\r' < "${WORK}/td-build/CMakeCache.txt" > "${CACHE_LF}"
verify_cmake_cache "${CACHE_LF}" "OPENSSL_INCLUDE_DIR" "${PREFIX}/include"
verify_cmake_cache "${CACHE_LF}" "ZLIB_INCLUDE_DIR" "${PREFIX}/include"
verify_cmake_cache "${CACHE_LF}" "ZLIB_LIBRARY|ZLIB_LIBRARY_RELEASE" "${ZLIB_LIB}"
if [[ "${PLATFORM}" == "windows" ]]; then
  verify_cmake_cache "${CACHE_LF}" "SSL_EAY_RELEASE|OPENSSL_SSL_LIBRARY" "${PREFIX}/lib/libssl.lib"
  verify_cmake_cache "${CACHE_LF}" "LIB_EAY_RELEASE|OPENSSL_CRYPTO_LIBRARY" "${PREFIX}/lib/libcrypto.lib"
else
  verify_cmake_cache "${CACHE_LF}" "OPENSSL_SSL_LIBRARY" "${PREFIX}/lib/libssl.a"
  verify_cmake_cache "${CACHE_LF}" "OPENSSL_CRYPTO_LIBRARY" "${PREFIX}/lib/libcrypto.a"
fi

cmake --build "${WORK}/td-build" --target tdjson --config Release --parallel "${TD_JOBS}"

rm -f "${OUT_DIR}"/*.dylib "${OUT_DIR}"/*.so "${OUT_DIR}"/*.dll

if [[ "${PLATFORM}" == "macos" ]]; then
  DST="${OUT_DIR}/libtdjson.dylib"
  cp -L "${WORK}/td-build/libtdjson.dylib" "${DST}"
  chmod 755 "${DST}"
  install_name_tool -id "@loader_path/libtdjson.dylib" "${DST}"
  strip -x "${DST}"
  codesign --force --sign - "${DST}"
  codesign --verify --strict "${DST}"
  otool -L "${DST}"
elif [[ "${PLATFORM}" == "linux" ]]; then
  DST="${OUT_DIR}/libtdjson.so"
  cp -L "${WORK}/td-build/libtdjson.so" "${DST}"
  chmod 755 "${DST}"
  strip --strip-unneeded "${DST}"
  ldd "${DST}"
elif [[ "${PLATFORM}" == "windows" ]]; then
  if [[ -f "${WORK}/td-build/tdjson.dll" ]]; then
    SRC_DLL="${WORK}/td-build/tdjson.dll"
  elif [[ -f "${WORK}/td-build/Release/tdjson.dll" ]]; then
    SRC_DLL="${WORK}/td-build/Release/tdjson.dll"
  else
    echo "Built tdjson.dll not found under ${WORK}/td-build" >&2
    exit 1
  fi
  DST="${OUT_DIR}/tdjson.dll"
  cp -L "${SRC_DLL}" "${DST}"
  chmod 755 "${DST}"
fi

ls -lh "${DST}"
echo "Successfully built ${DST}"
