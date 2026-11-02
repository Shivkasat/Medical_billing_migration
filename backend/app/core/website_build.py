"""
Processing of an accepted website ZIP into servable files (Custom Website Manager, release 1).

Runs in the WORKER process (`python -m app.worker`), never inside a web request, and never executes anything from the archive:
the ZIP is only read, member by member, in memory.

Pipeline for one `website_builds` row (queued -> building -> ready | failed | build_unavailable):
  1. the stored ZIP bytes must still match the sha256 recorded at upload (tamper / corruption check);
  2. the SAME inspector as the upload (core/website_zip.inspect_zip) runs again - defence in depth, the bytes are untrusted;
  3. `built_static` / `static_site` are processed as they are. A `react_vite_source` project is built first by core/website_sandbox.py
     (when WEBSITE_BUILD_RUNNER=local; otherwise `build_unavailable`) with the client's VITE_* variables; its OUTPUT folder is then processed
     like an uploaded static ZIP. Next.js is not supported (legacy rows fail with a clear message and keep their data);
  4. the archive is flattened (single top-level folder removed) and only an allow-list of web file types is kept (no source maps,
     no .ts/.tsx/.md/.lock ...); `index.html` must be present; the served size is capped;
  5. every file's sha256 is stored; for HTML the sha256 of each INLINE <script> / <style> is stored too, so the gateway can send a
     CSP that allows exactly those inline blocks (static-export frameworks emit bootstrap scripts) and nothing else;
  6. all rows are written in ONE transaction and the build is marked `ready` last - a half-processed version is never `ready`.
Claiming uses FOR UPDATE SKIP LOCKED on Postgres (several workers are safe); a crashed worker's claim is recovered after STALE_MINUTES.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import zipfile
from datetime import datetime, timedelta, timezone
from posixpath import basename, splitext

from sqlalchemy.orm import Session

from app.config import settings
from app.core import website_sandbox as sandbox
from app.core import website_zip as wz
from app.core.spa import _PINNED_MIME_TYPES
from app.models.website import WebsitePackage, WebsiteVersion
from app.core import website_env
from app.models.website_publish import WebsiteBuild, WebsiteBuildEnv, WebsiteFile

logger = logging.getLogger("billing.website")

PROCESSABLE_TYPES = ("built_static", "static_site")
STALE_MINUTES = 15   # must stay above sandbox.INSTALL_TIMEOUT + BUILD_TIMEOUT
MAX_ATTEMPTS = 3
SOURCE_NEEDS_BUILD = ("This is a React + Vite source project and the build runner is switched off on this server (WEBSITE_BUILD_RUNNER=local enables it). "
                      "Alternatively build it yourself and upload the built output folder (Vite `dist/`).")
LOG_CAP = 20000

# What may be SERVED (a subset of what the inspector lets through: source files, source maps, lock files and docs stay out).
CONTENT_TYPES = dict(_PINNED_MIME_TYPES)
CONTENT_TYPES.update({".htm": "text/html", ".xml": "application/xml", ".webmanifest": "application/manifest+json", ".avif": "image/avif",
                      ".otf": "font/otf", ".eot": "application/vnd.ms-fontobject", ".mp4": "video/mp4", ".webm": "video/webm"})
for _skip in (".map",):
    CONTENT_TYPES.pop(_skip, None)
SERVABLE_EXT = frozenset(CONTENT_TYPES)

_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script>", re.I | re.S)
_INLINE_STYLE = re.compile(r"<style[^>]*>(.*?)</style>", re.I | re.S)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def content_type_for(path: str) -> str | None:
    ext = splitext(path.lower())[1]
    ct = CONTENT_TYPES.get(ext)
    if ct and (ct.startswith("text/") or ct in ("application/json", "application/xml", "application/manifest+json")):
        ct += "; charset=utf-8"
    return ct


def manifest_hash(pairs) -> str:
    """sha256 over the sorted (path, file sha256) list - one value that pins the exact file set of a built version."""
    h = hashlib.sha256()
    for path, sha in sorted(pairs):
        h.update(f"{path}\0{sha}\n".encode())
    return h.hexdigest()


def inline_hashes(html: bytes) -> dict:
    text = html.decode("utf-8", "replace")

    def digest(body: str) -> str:
        return "sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode()

    return {"script": sorted({digest(m) for m in _INLINE_SCRIPT.findall(text) if m.strip()}),
            "style": sorted({digest(m) for m in _INLINE_STYLE.findall(text) if m.strip()})}


class BuildFailure(Exception):
    def __init__(self, message: str, status: str = "failed"):
        super().__init__(message)
        self.status = status


# ── queue ────────────────────────────────────────────────────────────────────────────────────

def drop_files(db: Session, version_id: int) -> None:
    db.query(WebsiteFile).filter_by(version_id=version_id).delete(synchronize_session=False)


def enqueue(db: Session, version: WebsiteVersion, requested_by: str) -> WebsiteBuild:
    """Create (or re-queue) the build row. Caller commits. A `building` row is left alone."""
    b = db.query(WebsiteBuild).filter_by(version_id=version.id, client_id=version.client_id).first()
    if b is None:
        b = WebsiteBuild(client_id=version.client_id, version_id=version.id, status="queued", attempts=0)
        db.add(b)
    elif b.status == "building":
        return b
    elif b.status != "queued":
        drop_files(db, version.id)
        b.status, b.attempts, b.error, b.file_count, b.total_bytes, b.manifest_sha256 = "queued", 0, None, 0, 0, None
        b.log, b.env_sha256 = None, None
    b.queued_at, b.claimed_at, b.finished_at, b.requested_by = _now(), None, None, requested_by[:120]
    db.flush()
    return b


def claim_next(db: Session) -> int | None:
    """Take the oldest queued build (and recover stale `building` rows). Returns the build id, committed as `building`."""
    cutoff = _now() - timedelta(minutes=STALE_MINUTES)
    for b in db.query(WebsiteBuild).filter(WebsiteBuild.status == "building").all():
        claimed = _aware(b.claimed_at)
        if claimed is None or claimed < cutoff:
            if b.attempts >= MAX_ATTEMPTS:
                b.status, b.error, b.finished_at = "failed", "Processing was interrupted too many times.", _now()
            else:
                b.status = "queued"
    db.flush()
    b = (db.query(WebsiteBuild).filter(WebsiteBuild.status == "queued")
         .order_by(WebsiteBuild.queued_at, WebsiteBuild.id).with_for_update(skip_locked=True).first())
    if b is None:
        db.commit()
        return None
    b.status, b.claimed_at, b.attempts = "building", _now(), (b.attempts or 0) + 1
    db.commit()
    return b.id


# ── processing ───────────────────────────────────────────────────────────────────────────────

def _extract(raw: bytes, insp: wz.Inspection) -> tuple[list[tuple[str, bytes]], int]:
    files: list[tuple[str, bytes]] = []
    skipped = 0
    total = 0
    cap = settings.website_max_served_bytes
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name.startswith("__MACOSX/") or basename(name).lower() in wz.IGNORED_NAMES:
                continue
            rel = name[len(insp.root_prefix):]
            parts = rel.split("/")
            if (not rel or wz._bad_path(rel) or any(p.startswith(".") for p in parts)
                    or splitext(rel.lower())[1] not in SERVABLE_EXT):
                skipped += 1
                continue
            with zf.open(info) as fh:
                data = fh.read(info.file_size + 1)
            if len(data) != info.file_size:
                raise BuildFailure(f"'{rel[:80]}' does not match the size the ZIP declares.")
            total += len(data)
            if total > cap:
                raise BuildFailure(f"The servable files are larger than {cap // (1024 * 1024)} MB.")
            files.append((rel, data))
    if len(files) > wz.MAX_FILES:
        raise BuildFailure(f"More than {wz.MAX_FILES} servable files.")
    if not any(p == "index.html" for p, _ in files):
        raise BuildFailure("index.html is missing from the servable files.")
    return files, skipped


def process_build(session_factory, build_id: int) -> str:
    """Process one claimed build. Returns the final status. Never raises."""
    with session_factory() as db:
        build = db.get(WebsiteBuild, build_id)
        if build is None:
            return "gone"
        logbuf: list[str] = []
        try:
            version = db.query(WebsiteVersion).filter_by(id=build.version_id, client_id=build.client_id).first()
            pkg = db.query(WebsitePackage).filter_by(version_id=build.version_id, client_id=build.client_id).first()
            if version is None or version.status != "validated" or pkg is None:
                raise BuildFailure("The stored ZIP for this version is missing.")
            raw = bytes(pkg.data)
            if hashlib.sha256(raw).hexdigest() != version.sha256:
                raise BuildFailure("The stored ZIP does not match its recorded checksum (corrupt or tampered). Upload it again.")
            insp = wz.inspect_zip(raw)
            if insp.detected_type in wz.UNSUPPORTED_TYPES or version.detected_type in wz.UNSUPPORTED_TYPES:
                # an upload stored before Next.js was dropped (its data stays) - it can no longer be built or published
                raise BuildFailure(wz.NEXT_MESSAGE)
            if not insp.ok:
                raise BuildFailure("The ZIP no longer passes inspection: " + " ".join(insp.errors[:3]))
            note = None
            if insp.detected_type in sandbox.SOURCE_TYPES:
                if not sandbox.runner_enabled():
                    raise BuildFailure(SOURCE_NEEDS_BUILD, status="build_unavailable")
                env = {r.name: r.value for r in db.query(WebsiteBuildEnv).filter_by(client_id=build.client_id).all()}
                try:
                    env = website_env.clean_env(env)
                except website_env.EnvError as e:
                    raise BuildFailure("A build variable is not valid: " + str(e))
                build.env_sha256 = website_env.env_hash(env)
                try:
                    raw, note = sandbox.build_source(raw, insp, env_vars=env, log=logbuf)
                except sandbox.SandboxError as e:
                    raise BuildFailure(str(e))
                # the build OUTPUT is untrusted: it goes through the very same inspector as an uploaded static ZIP
                insp = wz.inspect_zip(raw)
                if not insp.ok:
                    raise BuildFailure("The build output was refused: " + " ".join(insp.errors[:3]))
                if insp.detected_type not in PROCESSABLE_TYPES:
                    raise BuildFailure("The build output is not a static site.")
            elif insp.detected_type not in PROCESSABLE_TYPES:
                raise BuildFailure(SOURCE_NEEDS_BUILD, status="build_unavailable")
            files, skipped = _extract(raw, insp)

            drop_files(db, version.id)
            pairs, total = [], 0
            for path, data in files:
                sha = hashlib.sha256(data).hexdigest()
                ctype = content_type_for(path)
                ih = json.dumps(inline_hashes(data)) if path.lower().endswith((".html", ".htm")) else None
                db.add(WebsiteFile(client_id=build.client_id, version_id=version.id, path=path, content_type=ctype, size_bytes=len(data),
                                   sha256=sha, inline_hashes=ih, data=data))
                pairs.append((path, sha))
                total += len(data)
            build.file_count, build.total_bytes, build.manifest_sha256 = len(files), total, manifest_hash(pairs)
            msg = " ".join(x for x in (note, f"{skipped} source / non-web file(s) were not published." if skipped else None) if x)
            build.status, build.error, build.finished_at = "ready", (msg[:900] or None), _now()
            build.log = _join_log(logbuf)
            db.commit()
            return "ready"
        except BuildFailure as e:
            db.rollback()
            _mark(db, build_id, e.status, str(e), _join_log(logbuf))
            return e.status
        except Exception:   # never let one bad ZIP kill the worker loop
            logger.exception("website build %s failed unexpectedly", build_id)
            db.rollback()
            _mark(db, build_id, "failed", "Processing failed unexpectedly. See the server log.", _join_log(logbuf))
            return "failed"


def _join_log(parts: list[str]) -> str | None:
    text = "\n".join(p for p in parts if p).strip()
    return text[-LOG_CAP:] if text else None


def _mark(db: Session, build_id: int, status: str, error: str, log: str | None = None) -> None:
    """A failed / unavailable build: its OWN files are dropped and the reason + log are kept. The published pointer is never touched here."""
    b = db.get(WebsiteBuild, build_id)
    if b is not None:
        drop_files(db, b.version_id)
        b.status, b.error, b.finished_at, b.file_count, b.total_bytes, b.manifest_sha256 = status, error[:900], _now(), 0, 0, None
        b.log = log
        db.commit()


def tick(session_factory, limit: int = 5) -> dict:
    """One worker pass: process up to `limit` queued builds."""
    out = {"ready": 0, "failed": 0, "build_unavailable": 0}
    for _ in range(limit):
        with session_factory() as db:
            bid = claim_next(db)
        if bid is None:
            break
        status = process_build(session_factory, bid)
        out[status] = out.get(status, 0) + 1
    return out
