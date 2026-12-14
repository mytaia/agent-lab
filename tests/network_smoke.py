"""Manual Docker Worker probe using public example queries, no model request."""

import json

from packages.network import NETWORK, network_functions

tools = {fn.__name__: fn for fn in network_functions({"tools": list(NETWORK)})}
for name in ("WebFetch", "WebReader", "Browser"):
    result = json.loads(tools[name]("https://example.com/"))
    field = {"WebFetch": "content", "WebReader": "markdown", "Browser": "text"}[name]
    print(
        name,
        "OK"
        if "Example Domain" in result.get("title", "") + result.get(field, "")
        and result.get(field)
        else "unavailable",
        flush=True,
    )
for name in ("WebSearch", "NewsSearch", "ImageSearch"):
    result = json.loads(tools[name]("Python", 3))
    print(
        name,
        len(result.get("results", [])),
        [i.get("source") for i in result.get("results", [])],
        [(e["source"], e["status"]) for e in result.get("engines", [])],
        flush=True,
    )
