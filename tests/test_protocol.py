# SPDX-License-Identifier: GPL-3.0-only
"""Acceptance checks for the public JSON Lines boundary."""

import pytest
from pydantic import ValidationError

from soniccontour.protocol import Analyze, requests


@pytest.mark.parametrize(
    "line",
    [
        b"not-json",
        b"\xff",
        b'{"command":"stop"}',
        b'{"command":"warmup","paths":[]}',
        b'{"command":"shutdown","id":123}',
        b'{"command":"analyze","paths":[]}',
        b'{"command":"analyze","paths":[""]}',
        rb'{"command":"analyze","paths":["a\u0000b"]}',
    ],
)
def test_invalid_request(line: bytes) -> None:
    with pytest.raises(ValidationError):
        requests.validate_json(line)


def test_order_and_duplicates() -> None:
    request = requests.validate_json('{"command":"analyze","paths":["é","b","é"]}')
    assert isinstance(request, Analyze)
    assert request.paths == ["é", "b", "é"]
