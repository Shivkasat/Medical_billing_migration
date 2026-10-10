"""
Lenient JSON body reader — port of Flask's `request.get_json(force=True, silent=True) or {}`,
which client/routes.py uses on most write endpoints (first needed in Step 4b).

Flask behaviour kept 1:1:
  * Content-Type is ignored (force=True).
  * Missing / empty / malformed JSON is NOT an error (silent=True) — it becomes `{}`.
  * Any falsy JSON value (`null`, `0`, `""`, `[]`, `false`) also becomes `{}` (the `or {}`).

It is an *async* dependency only because reading the body needs `await`; the endpoints that use it
stay plain `def` (D2) — FastAPI awaits the dependency on the event loop and runs the endpoint in the
threadpool as usual.

    @router.post("/api/x")
    def save(data: Any = Depends(lenient_json)): ...
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import Request


async def lenient_json(request: Request) -> Any:
    raw = await request.body()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {}
    return data or {}
