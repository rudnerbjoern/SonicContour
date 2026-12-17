# SPDX-License-Identifier: GPL-3.0-only
"""Shared schema 1.0 fixtures for the synthetic demo."""

from pathlib import Path

import pytest

from soniccontour import Track


@pytest.fixture(scope="session")
def demo_json() -> bytes:
    """Read the saved demo analysis as JSON bytes."""
    return Path(__file__).with_name("fixtures").joinpath("demo-v1.json").read_bytes()


@pytest.fixture(scope="session")
def demo_track(demo_json: bytes) -> Track:
    """Load the demo track without decoding audio."""
    return Track.from_json(demo_json)
