"""S7: the register of RELEASES. The release PC signs a manifest (D19/D20); the owner pastes it here; this server VERIFIES the signature against the PUBLIC update keys
(keys/update_public_keys.json) and records it. It never signs an update, never uploads anything and never moves a channel pointer: "promote" stays a command on the
release PC. A FAKE manifest, a bad signature, an unknown key, a licence signature or a manifest of the wrong shape is refused."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import errors as E
from ..clock import iso
from ..context import Context
from ..models import Release
from ..update_verify import UpdateError, load_public_keys, parse_version, verify_manifest_document
from . import audit
from .admin import Principal


def update_keys(ctx: Context) -> dict[str, bytes]:
    try:
        return load_public_keys(json.loads(ctx.settings.update_public_keys_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, UpdateError):
        raise E.ApiError("The update public key file of this server is missing or not valid. Releases cannot be registered.") from None


def register(ctx: Context, db: Session, manifest_text: str, actor: Principal, ip: str | None) -> Release:
    keys = update_keys(ctx)
    try:
        payload = verify_manifest_document(manifest_text, keys)
        kid = json.loads(manifest_text)["signature"]["kid"]
    except UpdateError as exc:
        raise E.InvalidRequest(f"The manifest was refused: {exc.code}" + (f" ({exc})" if str(exc) and str(exc) != exc.code else "")) from None
    inst = payload["installer"]
    now = ctx.clock.now()
    r = Release(version=payload["version"], channel=payload["channel"], min_supported_version=payload["min_supported_version"], db_schema_revision=str(payload["db_schema_revision"]),
                notes=str(payload["notes"])[:20000], installer_sha256=inst["sha256"], installer_size=inst["size"], released_at=str(payload["released_at"])[:30],
                signed_by_kid=str(kid)[:60], manifest=json.loads(manifest_text), registered_at=now, registered_by=actor.username)
    try:
        with db.begin_nested():
            db.add(r)
            db.flush()
    except IntegrityError:
        raise E.Conflict(f"Version {payload['version']} is already registered on the {payload['channel']} channel.") from None
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="release.register", entity_type="release", entity_id=str(r.id),
                detail={"version": r.version, "channel": r.channel, "kid": r.signed_by_kid, "sha256": r.installer_sha256}, ip=ip)
    return r


def release_out(r: Release, *, with_manifest: bool = False) -> dict[str, Any]:
    out = {"id": str(r.id), "version": r.version, "channel": r.channel, "min_supported_version": r.min_supported_version, "db_schema_revision": r.db_schema_revision,
           "notes": r.notes, "installer_sha256": r.installer_sha256, "installer_size": r.installer_size, "released_at": r.released_at, "signed_by_kid": r.signed_by_kid,
           "registered_at": iso(r.registered_at), "registered_by": r.registered_by}
    if with_manifest:
        out["manifest"] = r.manifest
    return out


def list_releases(db: Session) -> list[Release]:
    rows = db.execute(select(Release)).scalars().all()
    return sorted(rows, key=lambda r: (parse_version(r.version), r.channel), reverse=True)
