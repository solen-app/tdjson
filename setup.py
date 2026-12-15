from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from setuptools import Distribution, setup
from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel

_ROOT = Path(__file__).resolve().parent
_LIB_DIR = _ROOT / "solen_tdjson" / "_lib"

_PLAT_LIB_MAP = {
    "macosx_11_0_arm64": "libtdjson.dylib",
    "manylinux_2_28_x86_64": "libtdjson.so",
    "win_amd64": "tdjson.dll",
}


def _default_plat_name() -> str:
    machine = platform.machine().lower()
    if sys.platform == "darwin" and machine == "arm64":
        return "macosx_11_0_arm64"
    if sys.platform.startswith("linux") and machine in {"x86_64", "amd64"}:
        return "manylinux_2_28_x86_64"
    if sys.platform == "win32" and machine in {"amd64", "x86_64"}:
        return "win_amd64"
    raise RuntimeError(
        f"Unsupported platform ({sys.platform}/{machine}); set SOLEN_TDJSON_PLAT_NAME explicitly."
    )


class BinaryDistribution(Distribution):
    """Force non-purelib platform wheel layout without CPython C extensions."""

    def has_ext_modules(self) -> bool:
        return True


class PlatformWheel(_bdist_wheel):
    """Emit py3-none-<platform> wheels bundling the prebuilt tdjson library."""

    def finalize_options(self) -> None:
        plat = os.environ.get("SOLEN_TDJSON_PLAT_NAME", "").strip() or _default_plat_name()
        expected_lib = _PLAT_LIB_MAP.get(plat)
        if expected_lib is None:
            raise RuntimeError(f"Unsupported SOLEN_TDJSON_PLAT_NAME: {plat!r}")

        present_libs = sorted(
            p.name
            for p in _LIB_DIR.iterdir()
            if p.is_file() and p.suffix in {".dylib", ".so", ".dll"}
        )
        if present_libs != [expected_lib]:
            raise RuntimeError(
                f"Expected solen_tdjson/_lib to contain only [{expected_lib!r}] for {plat}, "
                f"found {present_libs!r}"
            )

        self.plat_name = plat
        self.plat_name_supplied = True
        self.root_is_pure = False
        super().finalize_options()

    def get_tag(self) -> tuple[str, str, str]:
        return ("py3", "none", self.plat_name)


setup(
    distclass=BinaryDistribution,
    cmdclass={"bdist_wheel": PlatformWheel},
)
