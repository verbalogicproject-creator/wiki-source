"""Read wiki-source packs through a dependency-free, offline MCP stdio server."""

import argparse
import json
from pathlib import Path
import sys

if __package__:
    from . import packs
else:
    import packs


PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SELECTOR = {
    "pack_path": {"type": "string", "minLength": 1, "description": "Local expedition pack JSON path."},
    "revision": {"type": "string", "pattern": "^[0-9a-f]{64}$", "description": "Exact pack SHA-256 revision."},
    "store_path": {"type": "string", "minLength": 1, "description": "Local store holding the revisions directory."},
}
OPERATIONS = {
    "ask-pack": ("Answer from a local pack and return revision-bound citations.", "question", {
        "trace": {"type": "boolean", "description": "Show evidence, retrieval, ranking and answer decisions."},
    }),
    "open-citation": ("Reopen a saved source passage at its exact pack revision.", "citation_id", {}),
}


def selector_fields(fixed_pack):
    return {"revision": SELECTOR["revision"]} if fixed_pack else SELECTOR


def list_tools(fixed_pack):
    selection = {} if fixed_pack else {"oneOf": [
        {"required": ["pack_path"], "not": {"required": ["store_path"]}},
        {"required": ["revision", "store_path"], "not": {"required": ["pack_path"]}},
    ]}
    return [
        dict(name=name, description=description, inputSchema={
            "type": "object",
            "properties": {**selector_fields(fixed_pack), value: {"type": "string", "minLength": 1}, **extra},
            "required": [value],
            **selection,
            "additionalProperties": False,
        }, annotations={"readOnlyHint": True, "openWorldHint": False})
        for name, (description, value, extra) in OPERATIONS.items()
    ]


def tool_result(value):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=True)}],
            "structuredContent": value}


def local_path(value):
    if value.startswith(("//", "\\\\")) or Path(value).drive.startswith("\\\\"):
        raise ValueError("Supply a local filesystem path.")
    return Path(value)


def call_tool(params, fixed_pack):
    name = params.get("name")
    arguments = params.get("arguments", {})
    if not isinstance(name, str) or name not in OPERATIONS or not isinstance(arguments, dict):
        raise ValueError("Choose a listed tool and supply its arguments as an object.")
    _, field, extra = OPERATIONS[name]
    selector = selector_fields(fixed_pack)
    if arguments.keys() - (selector.keys() | {field} | extra.keys()):
        raise ValueError("Use only the fields defined by the selected tool.")
    for key in (selector.keys() & arguments.keys()) | {field}:
        if not isinstance(arguments.get(key), str) or not arguments[key].strip():
            raise ValueError(f"Supply a nonempty string for {key}.")
    if "trace" in arguments and not isinstance(arguments["trace"], bool):
        raise ValueError("Supply a boolean for trace.")
    selection = {key: arguments[key] for key in selector if key in arguments}
    for key in ("pack_path", "store_path"):
        if key in selection:
            selection[key] = local_path(selection[key])
    if fixed_pack:
        selection["pack_path"] = fixed_pack
    pack = packs.resolve_pack(**selection)
    if name == "ask-pack":
        return tool_result(packs.ask(pack, arguments[field], trace=arguments.get("trace", False)))
    return tool_result(packs.reopen(pack, arguments[field]))


def error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def reply(request, fixed_pack):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return error(None, -32600, "Invalid Request")
    if "id" not in request:
        return None
    request_id, method = request["id"], request["method"]
    params = request.get("params", {})
    if not isinstance(params, dict):
        return error(request_id, -32602, "Invalid params")
    if method == "initialize":
        protocol = params.get("protocolVersion")
        result = {"protocolVersion": protocol if protocol in PROTOCOLS else PROTOCOLS[0],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "wiki-source-packs", "version": "0.5.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": list_tools(fixed_pack)}
    elif method == "tools/call":
        try:
            result = call_tool(params, fixed_pack)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    else:
        return error(request_id, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", help="Serve only this local pack file.")
    args = parser.parse_args(argv)
    try:
        fixed_pack = local_path(args.pack) if args.pack else None
    except ValueError as exc:
        parser.error(str(exc))
    for line in sys.stdin.buffer:
        try:
            response = reply(json.loads(line), fixed_pack)
        except (UnicodeDecodeError, json.JSONDecodeError):
            response = error(None, -32700, "Parse error")
        if response is not None:
            print(json.dumps(response, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
