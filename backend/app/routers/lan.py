"""LAN Server endpoints (S4a). Registered ONLY when DEPLOY_MODE=lan_server (never in cloud, single, sync).

    GET  /api/lan/identity                    public, safe before login: who is this server (connectivity test of the client wizard)
    GET  /api/lan/ca.crt                      public: the store's CA certificate (public part), to compare / install on a client PC
    GET  /api/lan/sessions                    owner: active sessions / devices
    POST /api/lan/sessions/{sid}/revoke       owner: end one session
    POST /api/lan/sessions/logout-all         owner: end every session (the owner's own stays unless include_me is true)
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core import device_sessions
from app.core.audit import get_client_ip
from app.core.deps import ClientContext, require_client
from app.core.ratelimit import limiter
from app.database import get_db
from app.desktop import lan_cert, lan_identity
from app.models.platform import Client
from app.models.tenant import AuditLog
from app import runtime

router = APIRouter(prefix="/api/lan", tags=["lan"])


@router.get("/identity")
@limiter.limit("30/minute")
def identity(request: Request, db: Session = Depends(get_db)):
    info = lan_identity.base_info()
    tls = lan_cert.describe(runtime.resolve_paths().tls)
    row = db.query(Client.client_code).order_by(Client.id).first()
    return {"success": True, "product": "Medverse", "mode": "lan_server", "store_id": row[0] if row else None, "hostname": info["hostname"],
            "ips": info["ips"], "port": info["port"], "app_version": info["app_version"], "api_version": info["api_version"],
            "tls": {k: tls.get(k) for k in ("ready", "ca_sha256", "ca_not_after", "server_not_after")},
            "server_time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


@router.get("/ca.crt")
@limiter.limit("30/minute")
def ca_certificate(request: Request):
    pem = lan_cert.ca_public_pem(runtime.resolve_paths().tls)
    if pem is None:
        raise HTTPException(status_code=404, detail="This server has no certificate authority yet.")
    return Response(pem, media_type="application/x-x509-ca-cert", headers={"Content-Disposition": 'attachment; filename="medverse-lan-ca.crt"'})


def _owner(ctx: ClientContext = Depends(require_client)) -> ClientContext:
    if not ctx.user.is_owner:
        raise HTTPException(status_code=403, detail="Only the shop owner can manage signed-in devices.")
    return ctx


@router.get("/sessions")
def sessions(ctx: ClientContext = Depends(_owner), db: Session = Depends(get_db)):
    return {"success": True, "sessions": device_sessions.list_active(db, ctx.client.id, ctx.session.get("sid"))}


@router.post("/sessions/logout-all")
def logout_all(include_me: bool = False, request: Request = None, ctx: ClientContext = Depends(_owner), db: Session = Depends(get_db)):
    keep = None if include_me else ctx.session.get("sid")
    n = device_sessions.revoke_all(db, ctx.client.id, keep_sid=keep)
    db.add(AuditLog(client_id=ctx.client.id, user_id=ctx.user.id, user_label=ctx.user.name, action="sessions.logout_all",
                    details=f"{n} session(s) ended", ip_address=get_client_ip(request) if request else None))
    db.commit()
    return {"success": True, "ended": n}


@router.post("/sessions/{sid}/revoke")
def revoke_one(sid: str, request: Request, ctx: ClientContext = Depends(_owner), db: Session = Depends(get_db)):
    if not device_sessions.revoke(db, ctx.client.id, sid, "owner"):
        raise HTTPException(status_code=404, detail="That session was not found (it may have ended already).")
    db.add(AuditLog(client_id=ctx.client.id, user_id=ctx.user.id, user_label=ctx.user.name, action="sessions.revoke", details=f"session {sid[:8]}",
                    ip_address=get_client_ip(request)))
    db.commit()
    return {"success": True}
