# solen-tdjson

Prebuilt [TDLib](https://github.com/tdlib/td) (`tdjson`) shared libraries with lightweight Python `ctypes` bindings for macOS (`arm64`), Linux (`manylinux_2_28_x86_64`), and Windows (`win_amd64`).

Each wheel bundles a self-contained `tdjson` native library statically linked against:

- **TDLib**: `1.8.72` (commit `ba53e6aefe05047ca11c476bfad519c5d580e7d5`)
- **OpenSSL**: `3.5.9` (static, `no-shared`, `no-autoload-config`)
- **zlib**: `1.4` (static)

## Usage

```python
import json
import solen_tdjson

raw = solen_tdjson.td_execute(b'{"@type":"getOption","name":"version"}')
assert raw is not None
print(json.loads(raw)["value"])  # "1.8.72"

client_id = solen_tdjson.td_create_client_id()
solen_tdjson.td_send(client_id, b'{"@type":"getAuthorizationState"}')
update = solen_tdjson.td_receive(1.0)
```

## API

- `__version__: str` — bundled TDLib version (`"1.8.72"`).
- `td_create_client_id() -> int` — allocates a new TDLib client identifier.
- `td_send(client_id: int, request: bytes) -> None` — sends a UTF-8 JSON request (no embedded NUL bytes).
- `td_receive(timeout: float) -> bytes | None` — waits up to `timeout` seconds for an incoming response or update.
- `td_execute(request: bytes) -> bytes | None` — synchronously executes a supported TDLib request.

All native calls go through `ctypes.CDLL`, releasing the Python GIL while executing in C/C++.

## Licenses

The Python wrapper and build scripts are licensed under the MIT License (`LICENSE`).
Prebuilt wheels also include third-party license texts under `LICENSES/`:

- TDLib — Boost Software License 1.0 (`LICENSES/TDLib-BSL-1.0.txt`)
- OpenSSL — Apache License 2.0 (`LICENSES/OpenSSL-Apache-2.0.txt`)
- zlib — zlib License (`LICENSES/zlib.txt`)
