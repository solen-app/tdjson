from __future__ import annotations

import json
import ssl
from typing import Any

import pytest

import solen_tdjson


def test_ssl_and_version() -> None:
    assert ssl.OPENSSL_VERSION
    assert solen_tdjson.__version__ == "1.8.72"


def test_td_execute_version() -> None:
    raw = solen_tdjson.td_execute(b'{"@type":"getOption","name":"version"}')
    assert isinstance(raw, bytes)
    payload = json.loads(raw.decode("utf-8"))
    assert payload["@type"] == "optionValueString"
    assert payload["value"] == "1.8.72"


def test_client_lifecycle_smoke() -> None:
    client_id = solen_tdjson.td_create_client_id()
    assert isinstance(client_id, int)
    assert client_id > 0

    solen_tdjson.td_send(client_id, b'{"@type":"getOption","name":"version"}')
    raw = solen_tdjson.td_receive(1.0)
    assert raw is None or isinstance(raw, bytes)

    solen_tdjson.td_send(client_id, b'{"@type":"close"}')
    drained = solen_tdjson.td_receive(0.02)
    assert drained is None or isinstance(drained, bytes)


def test_input_validation() -> None:
    td_execute_any: Any = solen_tdjson.td_execute
    td_send_any: Any = solen_tdjson.td_send
    td_receive_any: Any = solen_tdjson.td_receive

    with pytest.raises(TypeError):
        td_execute_any('{"@type":"getOption","name":"version"}')

    with pytest.raises(ValueError):
        solen_tdjson.td_execute(b'{"@type":"getOption"}\x00')

    with pytest.raises(TypeError):
        td_send_any(1, '{"@type":"close"}')

    with pytest.raises(ValueError):
        solen_tdjson.td_send(1, b'{"@type":"close"}\x00')

    with pytest.raises(TypeError):
        td_send_any(True, b'{"@type":"close"}')

    with pytest.raises(ValueError):
        solen_tdjson.td_send(1 + (1 << 32), b'{"@type":"close"}')

    with pytest.raises(ValueError):
        solen_tdjson.td_send(-(1 << 31) - 1, b'{"@type":"close"}')

    with pytest.raises(TypeError):
        td_receive_any(True)

    with pytest.raises(ValueError):
        solen_tdjson.td_receive(-0.1)

    with pytest.raises(ValueError):
        solen_tdjson.td_receive(float("nan"))
