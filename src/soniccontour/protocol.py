# SPDX-License-Identifier: GPL-3.0-only
"""JSON Lines requests for the public CLI worker."""

from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .models import Model


class Command(Model):
    id: str | None = None


class Warmup(Command):
    command: Literal["warmup"]


class Analyze(Command):
    command: Literal["analyze"]
    paths: list[Annotated[str, Field(min_length=1, pattern=r"^[^\x00]+$")]] = Field(min_length=1)


class Shutdown(Command):
    command: Literal["shutdown"]


type Request = Annotated[Warmup | Analyze | Shutdown, Field(discriminator="command")]
requests = TypeAdapter(Request)
