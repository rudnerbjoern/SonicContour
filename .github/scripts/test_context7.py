# SPDX-License-Identifier: GPL-3.0-only
"""Check repository-specific Context7 policy without contacting the service."""

import json
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "https://context7.com/schema/context7.json"
DEFAULT_EXCLUSIONS = {
    "CHANGELOG.md",
    "changelog.md",
    "CHANGELOG.mdx",
    "changelog.mdx",
    "LICENSE.md",
    "license.md",
    "CODE_OF_CONDUCT.md",
    "code_of_conduct.md",
    "NEWS.md",
}
PUBLIC_GUIDES = {
    "algorithms.md",
    "cli.md",
    "dependencies.md",
    "integrations/djay-osc.md",
    "integrations/lighting-plan-v1.md",
    "integrations/lighting-presets-v1.md",
    "json.md",
    "listening.md",
    "performance.md",
    "python-api.md",
    "worker.md",
}


def test_context7_sources() -> None:
    config = json.loads((ROOT / "context7.json").read_text(encoding="utf-8"))
    # Closed subset of the owner schema. Adding branches, versions, folder
    # overrides or extensions requires reviewing their indexing effects.
    properties = {
        "$schema": {"const": SCHEMA},
        "projectTitle": {"const": "SonicContour"},
        "description": {"type": "string", "minLength": 10, "maxLength": 500},
        "folders": {"const": ["docs"]},
        "excludeFiles": {
            "type": "array",
            "uniqueItems": True,
            "maxItems": 100,
            "items": {"type": "string", "pattern": r"^[^/\\]+$", "maxLength": 255},
        },
        "rules": {
            "type": "array",
            "minItems": 1,
            "maxItems": 50,
            "uniqueItems": True,
            "items": {"type": "string", "pattern": r"\S", "maxLength": 255},
        },
    }
    jsonschema.validate(
        config,
        {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    )
    assert (ROOT / "README.md").is_file()  # Included even with a folder filter.
    docs = ROOT / config["folders"][0]
    assert docs.is_dir()
    excluded = set(config["excludeFiles"])
    assert DEFAULT_EXCLUSIONS <= excluded
    # Review new files even when their extension is not yet a documented format.
    files = [p for p in docs.rglob("*") if p.is_file() and p.suffix not in {".png", ".json"}]
    assert excluded - DEFAULT_EXCLUSIONS <= {p.name for p in files}
    selected = {p.relative_to(docs).as_posix() for p in files if p.name not in excluded}
    assert selected == PUBLIC_GUIDES


if __name__ == "__main__":
    # Opt-in live schema check. Never a dependency of pytest or release jobs.
    from urllib.request import urlopen

    test_context7_sources()
    with urlopen(SCHEMA, timeout=15) as response:
        jsonschema.validate(json.loads((ROOT / "context7.json").read_bytes()), json.load(response))
    print("Validated context7.json against", SCHEMA)
