"""
Client portal settings router — Step 4b (port of app/client/routes.py in billing_app_full:
api_get_settings 363, api_save_settings 372).

    GET  /api/settings   <- Flask GET  /api/settings   (any logged-in user, no permission code)
    POST /api/settings   <- Flask POST /api/settings   (permission `settings.edit`)

Response shapes are the Flask ones, byte for byte:
    GET  -> {"success": true, "settings": {"name", "address", "phone"}}
    POST -> {"success": true, "message": "Settings saved."}

Decided difference from Flask (D20, see MIGRATION_TRACKER): the audit row is added BEFORE the single
commit. Flask called log_tenant_action() after db.session.commit() and never committed again, so the
`settings.edit` audit row was silently rolled back at request teardown (reproduced, see tracker).

NOTE: no `from __future__ import annotations` — keeps FastAPI's dependency/annotation resolution simple.
"""
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.shop import SHOP_SETTING_KEYS, get_shop_info, set_setting
from app.core.tenancy import TenantScope
from app.database import get_db

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def get_settings(ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    return {"success": True, "settings": get_shop_info(t)}


@router.post("")
def save_settings(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("settings.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    # Flask: `request.get_json(force=True, silent=True) or {}`. A non-object body (list / string / number)
    # is treated as "no fields" here; Flask would 500 on some of those (e.g. `5`) — harmless difference.
    if not isinstance(data, dict):
        data = {}

    for key in SHOP_SETTING_KEYS:      # fixed order, only the keys that were sent
        if key in data:
            set_setting(t, key, data[key])

    # Flask lists the sent known keys in the order the client sent them.
    sent = ", ".join(k for k in data if k in SHOP_SETTING_KEYS)
    log_tenant_action(db, ctx, request, "settings.edit", f"Updated shop settings: {sent}")   # D20: before commit
    db.commit()
    return {"success": True, "message": "Settings saved."}
