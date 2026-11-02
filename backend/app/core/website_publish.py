"""
Publish / activate / rollback / unpublish for the Custom Website Manager (release 1).

The ONLY thing that makes an uploaded site visible is the single `website_publications` row of a client. Every change to it
(publish, rollback, unpublish) happens in ONE transaction together with its audit event, under a row lock, with an optimistic check
(`expected_live_version_id`): two admins cannot silently overwrite each other, and a failure leaves the previous site live.
`website_versions.is_current` ("selected design") is a different thing and is never read here.
A version can only go live when: it is validated, its build is `ready`, its stored file list matches the manifest hash recorded at
build time, and it contains index.html. Rollback may only target a version that was published before.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import site_gateway, website_env
from app.core import website_zip as wz
from app.core.website_build import manifest_hash
from app.models.platform import Client
from app.models.website import WebsiteVersion
from app.models.website_publish import WebsiteBuild, WebsiteBuildEnv, WebsiteFile, WebsitePublication, WebsitePublishEvent

Audit = Callable[[str, str], None]   # (action, details) -> adds the platform audit row inside the same transaction


class PublishError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def live_version_id(db: Session, client_id: int) -> Optional[int]:
    pub = db.query(WebsitePublication).filter_by(client_id=client_id).first()
    return pub.version_id if pub else None


def _check_ready(db: Session, client: Client, v: WebsiteVersion) -> None:
    if v.status != "validated":
        raise PublishError(409, "Only a validated version can be published.")
    b = db.query(WebsiteBuild).filter_by(version_id=v.id, client_id=client.id).first()
    if b is None or b.status != "ready":
        raise PublishError(409, "This version has not been processed successfully yet. Build it first.")
    rows = db.query(WebsiteFile.path, WebsiteFile.sha256).filter_by(version_id=v.id, client_id=client.id).all()
    paths = {p for p, _ in rows}
    if (len(rows) != b.file_count or "index.html" not in paths or manifest_hash([(p, s) for p, s in rows]) != b.manifest_sha256):
        raise PublishError(409, "The processed files of this version are incomplete or changed. Build it again.")


def _event(db: Session, client: Client, action: str, frm: Optional[WebsiteVersion], to: Optional[WebsiteVersion], actor: str, ip: str,
           reason: str, detail: str = "") -> None:
    db.add(WebsitePublishEvent(client_id=client.id, action=action, from_version_id=frm.id if frm else None, to_version_id=to.id if to else None,
                               from_version_no=frm.version_no if frm else None, to_version_no=to.version_no if to else None,
                               actor=actor[:120], ip_address=(ip or "")[:64], reason=(reason or "")[:300], detail=detail[:900]))


def _lock_publication(db: Session, client_id: int) -> Optional[WebsitePublication]:
    return db.query(WebsitePublication).filter_by(client_id=client_id).with_for_update().first()


def _expect(pub: Optional[WebsitePublication], expected: Optional[int]) -> None:
    live = pub.version_id if pub else None
    if live != expected:
        raise PublishError(409, "The live website changed while you were looking at it. Reload and try again.")


def activate(db: Session, client: Client, action: str, target_id: int, expected_live: Optional[int], actor: str, ip: str,
             reason: str, audit: Audit) -> dict:
    """action = 'publish' | 'rollback'. Returns {"from": id|None, "to": id, "revision": n}."""
    try:
        pub = _lock_publication(db, client.id)
        _expect(pub, expected_live)
        v = db.query(WebsiteVersion).filter_by(id=target_id, client_id=client.id).first() if 0 < target_id < 2**31 else None
        if v is None:
            raise PublishError(404, "Website version not found.")
        if pub is not None and pub.version_id == v.id:
            raise PublishError(409, "This version is already live.")
        if action == "publish" and v.detected_type in wz.UNSUPPORTED_TYPES:
            raise PublishError(409, wz.NEXT_MESSAGE)    # a legacy Next.js upload keeps its data but cannot be published again
        _check_ready(db, client, v)
        if action == "rollback":
            was = db.query(WebsitePublishEvent.id).filter(WebsitePublishEvent.client_id == client.id, WebsitePublishEvent.to_version_id == v.id,
                                                          WebsitePublishEvent.action.in_(("publish", "rollback"))).first()
            if was is None:
                raise PublishError(409, "This version was never published, so it is not a rollback target. Use Publish.")
        frm = db.query(WebsiteVersion).filter_by(id=pub.version_id, client_id=client.id).first() if pub else None
        if pub is None:
            pub = WebsitePublication(client_id=client.id, version_id=v.id, revision=1)
            db.add(pub)
        else:
            pub.version_id, pub.revision = v.id, (pub.revision or 0) + 1
        pub.published_by, pub.published_at = actor[:120], datetime.now(timezone.utc)
        pub.verified_at, pub.verified_version_id = None, None
        db.flush()
        _event(db, client, action, frm, v, actor, ip, reason)
        audit(f"website.{action}", f"v{frm.version_no if frm else '-'} -> v{v.version_no}" + (f": {reason[:200]}" if reason else ""))
        db.commit()
    except PublishError:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise PublishError(409, "Another publish is in progress for this client. Reload and try again.")
    except Exception:
        db.rollback()
        raise
    site_gateway.invalidate_cache()
    return {"from": frm.id if frm else None, "to": v.id, "revision": pub.revision}


def unpublish(db: Session, client: Client, expected_live: Optional[int], actor: str, ip: str, reason: str, audit: Audit) -> dict:
    try:
        pub = _lock_publication(db, client.id)
        _expect(pub, expected_live)
        if pub is None:
            raise PublishError(409, "No custom website is live for this client.")
        frm = db.query(WebsiteVersion).filter_by(id=pub.version_id, client_id=client.id).first()
        db.delete(pub)
        db.flush()
        _event(db, client, "unpublish", frm, None, actor, ip, reason)
        audit("website.unpublish", f"v{frm.version_no if frm else '-'} unpublished - the built-in storefront is shown again")
        db.commit()
    except PublishError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    site_gateway.invalidate_cache()
    return {"from": frm.id if frm else None}


def rollback_target(db: Session, client_id: int) -> Optional[int]:
    """The most recent earlier published version that can still go live (exists, validated, build ready)."""
    live = live_version_id(db, client_id)
    seen: set[int] = set()
    for ev in db.query(WebsitePublishEvent).filter(WebsitePublishEvent.client_id == client_id, WebsitePublishEvent.action.in_(("publish", "rollback"))) \
            .order_by(WebsitePublishEvent.id.desc()).all():
        vid = ev.to_version_id
        if vid is None or vid == live or vid in seen:
            continue
        seen.add(vid)
        v = db.query(WebsiteVersion).filter_by(id=vid, client_id=client_id, status="validated").first()
        b = db.query(WebsiteBuild).filter_by(version_id=vid, client_id=client_id, status="ready").first() if v else None
        if v and b:
            return vid
    return None


def overview_extras(db: Session, client_id: int, version_rows: list[WebsiteVersion], serving_enabled: bool) -> dict:
    """Extra keys for the Super Admin overview (the phase-1 overview itself is unchanged)."""
    ids = [v.id for v in version_rows]
    builds = {b.version_id: b for b in db.query(WebsiteBuild).filter(WebsiteBuild.client_id == client_id, WebsiteBuild.version_id.in_(ids or [0])).all()}
    pub = db.query(WebsitePublication).filter_by(client_id=client_id).first()
    events = db.query(WebsitePublishEvent).filter_by(client_id=client_id).order_by(WebsitePublishEvent.id.desc()).limit(30).all()
    published_before = {vid for (vid,) in db.query(WebsitePublishEvent.to_version_id)
                        .filter(WebsitePublishEvent.client_id == client_id, WebsitePublishEvent.action.in_(("publish", "rollback"))).all()}
    live = pub.version_id if pub else None
    cur_env = {r.name: r.value for r in db.query(WebsiteBuildEnv).filter_by(client_id=client_id).all()}
    cur_hash = website_env.env_hash(cur_env)
    per_version = {}
    last_ok = None
    for v in version_rows:
        b = builds.get(v.id)
        if b and b.status == "ready" and b.finished_at and (last_ok is None or b.finished_at > last_ok[1]):
            last_ok = (v.version_no, b.finished_at)
        per_version[v.id] = {
            "build_status": b.status if b else "not_built", "build_error": b.error if b else None,
            "build_files": b.file_count if b else 0, "build_bytes": b.total_bytes if b else 0,
            "build_finished_at": b.finished_at.isoformat() if b and b.finished_at else None, "has_build_log": bool(b and b.log),
            # a source build made with other VITE_* values than the ones stored now: rebuild to apply them
            "env_stale": bool(b and b.status == "ready" and b.env_sha256 and b.env_sha256 != cur_hash),
            "is_live": v.id == live,
            "deployment_status": "live" if v.id == live else ("previous" if v.id in published_before else "not_deployed"),
        }
    live_v = next((v for v in version_rows if v.id == live), None)
    return {
        "versions": per_version,
        "last_successful_build": {"version_no": last_ok[0], "finished_at": last_ok[1].isoformat()} if last_ok else None,
        "publication": {
            "live_version_id": live, "live_version_no": live_v.version_no if live_v else None, "revision": pub.revision if pub else None,
            "published_at": pub.published_at.isoformat() if pub and pub.published_at else None, "published_by": pub.published_by if pub else None,
            "verified": bool(pub and pub.verified_at and pub.verified_version_id == pub.version_id),
            "verified_at": pub.verified_at.isoformat() if pub and pub.verified_at else None,
            "serving_enabled": serving_enabled, "rollback_target_id": rollback_target(db, client_id),
        },
        "history": [{"id": e.id, "action": e.action, "from_version_no": e.from_version_no, "to_version_no": e.to_version_no, "actor": e.actor,
                     "reason": e.reason or "", "detail": e.detail or "", "created_at": e.created_at.isoformat() if e.created_at else None} for e in events],
    }
