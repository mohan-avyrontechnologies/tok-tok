"""Export the machine-readable contract from the Python backend.

Writes two artefacts that the TypeScript generators consume:

  packages/api-client/openapi.json          FastAPI's OpenAPI 3.1 document
  packages/contracts/socket-events.json     JSON Schema for socket payloads

The socket payloads need their own file because they never appear in the
OpenAPI document — they are not HTTP.

Run via ``npm run generate``; this is not meant to be invoked directly.
"""

from __future__ import annotations

import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "services" / "api"))

from pydantic.json_schema import models_json_schema  # noqa: E402

from toktok.main import api_app  # noqa: E402
from toktok.realtime.events import (  # noqa: E402
    CLIENT_EVENT_PAYLOADS,
    SERVER_EVENT_PAYLOADS,
)


def write_json(path: pathlib.Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Stable key order and a trailing newline so regeneration is byte-identical
    # and the --check diff means something.
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {path.relative_to(REPO_ROOT)}")  # noqa: T201


def main() -> int:
    write_json(REPO_ROOT / "packages/api-client/openapi.json", api_app.openapi())

    all_models = list(SERVER_EVENT_PAYLOADS.values()) + list(CLIENT_EVENT_PAYLOADS.values())
    _, top = models_json_schema(
        [(model, "serialization") for model in all_models],
        ref_template="#/definitions/{model}",
    )
    # json-schema-to-typescript reads draft-07 `definitions`; pydantic emits
    # `$defs`. Rename rather than post-process the generated TypeScript.
    definitions = top.get("$defs", {})

    # Pydantic titles every field ("Conversation Id"), and json-schema-to-typescript
    # turns any titled subschema into its own named alias — so `conversation_id`
    # comes out as `ConversationId2` instead of `string`. Model titles stay,
    # since those become the interface names.
    def strip_field_titles(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "properties" and isinstance(value, dict):
                    for prop in value.values():
                        if isinstance(prop, dict):
                            prop.pop("title", None)
                            strip_field_titles(prop)
                else:
                    strip_field_titles(value)
        elif isinstance(node, list):
            for item in node:
                strip_field_titles(item)

    strip_field_titles(definitions)

    # The generator only emits a definition something references, and a bare
    # bag of $defs references nothing — so wrap them in a root object whose
    # properties point at each one. The root interface is a by-product; the
    # payload interfaces are what we actually want.
    schema = {
        "title": "SocketPayloadRegistry",
        "type": "object",
        "additionalProperties": False,
        "properties": {name: {"$ref": f"#/definitions/{name}"} for name in sorted(definitions)},
        "required": sorted(definitions),
        "definitions": definitions,
    }

    write_json(
        REPO_ROOT / "packages/contracts/socket-events.json",
        {
            "schema": schema,
            "serverEvents": {
                event.value: model.__name__ for event, model in SERVER_EVENT_PAYLOADS.items()
            },
            "clientEvents": {
                event.value: model.__name__ for event, model in CLIENT_EVENT_PAYLOADS.items()
            },
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
