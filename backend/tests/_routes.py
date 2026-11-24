"""Route + middleware fingerprint of a FastAPI app (used by the DEPLOY_MODE tests and scripts/routes_by_mode.py).

FastAPI >= 0.16x keeps `include_router` results as lazy `_IncludedRouter` objects in `app.routes`, so a plain loop
over `app.routes` misses most paths. `flatten_routes` walks into them (prefix + nested includes) and returns
(methods, path, endpoint) tuples in registration order.
"""
from __future__ import annotations


def _walk(routes, prefix: str = ""):
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:                       # fastapi _IncludedRouter
            ctx = getattr(r, "include_context", None)
            yield from _walk(inner.routes, prefix + (getattr(ctx, "prefix", "") or ""))
            continue
        path = getattr(r, "path", None)
        if path is None:
            continue
        methods = ",".join(sorted(getattr(r, "methods", None) or [])) or "-"
        ep = getattr(r, "endpoint", None)
        name = f"{ep.__module__}.{ep.__qualname__}" if ep is not None else type(r).__name__
        yield methods, prefix + path, name


def flatten_routes(app) -> list[tuple[str, str, str]]:
    return list(_walk(app.routes))


def middleware_names(app) -> list[str]:
    return [getattr(m, "cls", type(m)).__name__ for m in app.user_middleware]


def fingerprint(app) -> str:
    lines = ["# ROUTES (in registration order)"]
    lines += [f"{m} {p} -> {e}" for m, p, e in flatten_routes(app)]
    lines.append("# MIDDLEWARE (outermost first)")
    lines += middleware_names(app)
    return "\n".join(lines) + "\n"
