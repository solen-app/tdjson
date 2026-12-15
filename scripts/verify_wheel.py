"""Verify built solen-tdjson wheels: metadata, licenses, OpenSSL version, and native deps."""

from __future__ import annotations

import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

EXPECTED_VERSION = "1.8.72"
REQUIRED_LICENSES = {
    "LICENSE",
    "LICENSES/OpenSSL-Apache-2.0.txt",
    "LICENSES/TDLib-BSL-1.0.txt",
    "LICENSES/zlib.txt",
}
PLAT_TO_LIB = {
    "macosx_11_0_arm64": "libtdjson.dylib",
    "manylinux_2_28_x86_64": "libtdjson.so",
    "win_amd64": "tdjson.dll",
}


def _check_wheel_archive(wheel_path: Path, expected_plat: str) -> bytes:
    expected_lib = PLAT_TO_LIB[expected_plat]
    expected_name = f"solen_tdjson-{EXPECTED_VERSION}-py3-none-{expected_plat}.whl"
    if wheel_path.name != expected_name:
        raise AssertionError(f"Unexpected wheel filename: {wheel_path.name} != {expected_name}")

    with zipfile.ZipFile(wheel_path, "r") as zf:
        names = set(zf.namelist())
        required_files = {
            "solen_tdjson/__init__.py",
            "solen_tdjson/__init__.pyi",
            "solen_tdjson/py.typed",
            f"solen_tdjson/_lib/{expected_lib}",
        }
        missing = required_files - names
        if missing:
            raise AssertionError(f"Missing files in wheel: {sorted(missing)}")

        bundled_libs = [
            n
            for n in names
            if n.startswith("solen_tdjson/_lib/") and not n.endswith("/")
        ]
        if bundled_libs != [f"solen_tdjson/_lib/{expected_lib}"]:
            raise AssertionError(f"Unexpected _lib contents in wheel: {bundled_libs}")

        dist_info_prefix = f"solen_tdjson-{EXPECTED_VERSION}.dist-info/"
        wheel_meta = zf.read(f"{dist_info_prefix}WHEEL").decode("utf-8")
        if "Root-Is-Purelib: false" not in wheel_meta:
            raise AssertionError(f"WHEEL metadata must mark Root-Is-Purelib: false:\n{wheel_meta}")
        if f"Tag: py3-none-{expected_plat}" not in wheel_meta:
            raise AssertionError(f"WHEEL metadata missing expected tag:\n{wheel_meta}")

        license_prefix = f"{dist_info_prefix}licenses/"
        present_licenses = {
            n[len(license_prefix) :]
            for n in names
            if n.startswith(license_prefix) and not n.endswith("/")
        }
        missing_licenses = REQUIRED_LICENSES - present_licenses
        if missing_licenses:
            raise AssertionError(
                f"Missing license files in .dist-info/licenses/: {sorted(missing_licenses)} "
                f"(present: {sorted(present_licenses)})"
            )

        return zf.read(f"solen_tdjson/_lib/{expected_lib}")


def _check_openssl_markers(lib_bytes: bytes) -> None:
    if b"OpenSSL 3.5.9" not in lib_bytes:
        raise AssertionError("Native library does not contain 'OpenSSL 3.5.9' version string")
    if b"OpenSSL 1.1." in lib_bytes:
        raise AssertionError("Native library unexpectedly contains 'OpenSSL 1.1.' string")


def _check_macos_binary(lib_path: Path) -> None:
    otool_out = subprocess.check_output(["otool", "-L", str(lib_path)], text=True)
    print(otool_out)
    lines = otool_out.splitlines()
    if len(lines) < 2:
        raise AssertionError(f"Unexpected otool -L output:\n{otool_out}")
    install_name = lines[1].strip().split(" (", 1)[0]
    if install_name != "@loader_path/libtdjson.dylib":
        raise AssertionError(f"Unexpected dylib install name: {install_name}")

    deps = []
    for line in lines[2:]:
        dep = line.strip().split(" (", 1)[0]
        if dep:
            deps.append(dep)

    for dep in deps:
        if "/opt/homebrew" in dep or "/usr/local" in dep:
            raise AssertionError(f"Forbidden non-system dylib dependency: {dep}")
        low = dep.lower()
        if any(bad in low for bad in ("libssl", "libcrypto", "libz.")):
            raise AssertionError(f"Forbidden external OpenSSL/zlib dependency: {dep}")
        if not (dep.startswith("/usr/lib/") or dep.startswith("/System/Library/")):
            raise AssertionError(f"Unexpected macOS dylib dependency: {dep}")

    load_cmds = subprocess.check_output(["otool", "-l", str(lib_path)], text=True)
    if "minos 11.0" not in load_cmds:
        raise AssertionError("Expected macOS LC_BUILD_VERSION minos 11.0 in libtdjson.dylib")

    subprocess.run(["codesign", "--verify", "--strict", str(lib_path)], check=True)


def _check_linux_binary(lib_path: Path) -> None:
    ldd_out = subprocess.check_output(["ldd", str(lib_path)], text=True)
    print(ldd_out)
    for line in ldd_out.splitlines():
        low = line.lower()
        if any(bad in low for bad in ("libssl", "libcrypto", "libz.so")):
            raise AssertionError(f"Forbidden external OpenSSL/zlib dependency: {line}")

    ver_out = subprocess.check_output(["readelf", "-V", "--wide", str(lib_path)], text=True)
    glibc_versions: set[tuple[int, int, int]] = set()
    for match in re.finditer(r"GLIBC_(\d+)\.(\d+)(?:\.(\d+))?", ver_out):
        ver = (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
        glibc_versions.add(ver)
    if not glibc_versions:
        raise AssertionError("Failed to find any GLIBC version requirements in libtdjson.so")
    max_glibc = max(glibc_versions)
    print(f"Max GLIBC symbol version: {max_glibc}")
    if max_glibc > (2, 28, 0):
        raise AssertionError(f"GLIBC requirement {max_glibc} exceeds manylinux_2_28 (2.28.0)")

    nm_out = subprocess.check_output(["nm", "-D", "--defined-only", str(lib_path)], text=True)
    leaked = [
        line
        for line in nm_out.splitlines()
        if re.search(r"\b(SSL_|EVP_|OPENSSL_|deflateInit|inflateInit)\w*", line)
    ]
    if leaked:
        raise AssertionError(
            f"Static OpenSSL/zlib symbols leaked into dynamic symbol table: {leaked[:10]}"
        )


def _parse_pe_imports(data: bytes) -> list[str]:
    if data[:2] != b"MZ":
        raise AssertionError("Not a valid PE file (missing MZ header)")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_offset : pe_offset + 4] != b"PE\x00\x00":
        raise AssertionError("Not a valid PE file (missing PE signature)")

    coff_offset = pe_offset + 4
    num_sections = struct.unpack_from("<H", data, coff_offset + 2)[0]
    opt_header_size = struct.unpack_from("<H", data, coff_offset + 16)[0]
    opt_offset = coff_offset + 20
    magic = struct.unpack_from("<H", data, opt_offset)[0]
    if magic != 0x20B:
        raise AssertionError(f"Expected PE32+ (64-bit) image, got magic {hex(magic)}")

    # PE32+ DataDirectory starts at opt_offset + 112; entry 1 is Import Table.
    import_rva, import_size = struct.unpack_from("<II", data, opt_offset + 112 + 8)
    if import_rva == 0 or import_size == 0:
        raise AssertionError("PE image has no import directory")

    sections: list[tuple[int, int, int, int]] = []
    sec_offset = opt_offset + opt_header_size
    for i in range(num_sections):
        entry = sec_offset + i * 40
        virtual_size, virtual_addr, raw_size, raw_ptr = struct.unpack_from(
            "<IIII", data, entry + 8
        )
        sections.append((virtual_addr, max(virtual_size, raw_size), raw_ptr, raw_size))

    def rva_to_offset(rva: int) -> int:
        for vaddr, vsize, raw_ptr, _ in sections:
            if vaddr <= rva < vaddr + vsize:
                return raw_ptr + (rva - vaddr)
        raise AssertionError(f"RVA {hex(rva)} outside PE sections")

    imports: list[str] = []
    desc_off = rva_to_offset(import_rva)
    while True:
        orig_first_thunk, timestamp, forwarder, name_rva, first_thunk = struct.unpack_from(
            "<IIIII", data, desc_off
        )
        if orig_first_thunk == 0 and name_rva == 0 and first_thunk == 0:
            break
        name_off = rva_to_offset(name_rva)
        end_off = data.index(b"\x00", name_off)
        imports.append(data[name_off:end_off].decode("ascii", errors="replace"))
        desc_off += 20

    return imports


def _check_windows_binary(lib_bytes: bytes) -> None:
    imports = _parse_pe_imports(lib_bytes)
    print(f"PE imported DLLs: {imports}")
    lowered = {dll.lower() for dll in imports}
    if "kernel32.dll" not in lowered or "ws2_32.dll" not in lowered:
        raise AssertionError(f"Unexpected PE import list (missing core Windows DLLs): {imports}")
    for dll in imports:
        low = dll.lower()
        if any(bad in low for bad in ("libcrypto", "libssl", "zlib", "zdll", "libz", "openssl")):
            raise AssertionError(f"Forbidden external OpenSSL/zlib DLL dependency: {dll}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <wheel_path> <expected_platform>", file=sys.stderr)
        return 2

    wheel_path = Path(sys.argv[1]).resolve()
    expected_plat = sys.argv[2]
    if expected_plat not in PLAT_TO_LIB:
        print(f"Unknown platform tag: {expected_plat}", file=sys.stderr)
        return 2

    lib_bytes = _check_wheel_archive(wheel_path, expected_plat)
    _check_openssl_markers(lib_bytes)

    with tempfile.TemporaryDirectory() as tmp:
        extracted = Path(tmp) / PLAT_TO_LIB[expected_plat]
        extracted.write_bytes(lib_bytes)
        if expected_plat == "macosx_11_0_arm64":
            _check_macos_binary(extracted)
        elif expected_plat == "manylinux_2_28_x86_64":
            _check_linux_binary(extracted)
        elif expected_plat == "win_amd64":
            _check_windows_binary(lib_bytes)

    print(f"Verified wheel OK: {wheel_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
