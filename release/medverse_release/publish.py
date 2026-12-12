"""Upload and promote. DEFAULT IS A DRY RUN: plans are lists of operations that are printed, not executed. A real run needs
--execute AND boto3 AND the owner's AWS credentials; nothing in the test suite or in the sandbox ever does that."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import guard, signing
from . import manifest as M
from . import update_verify as V

IMMUTABLE = "public, max-age=31536000, immutable"
SHORT = "no-cache, max-age=60"


@dataclass(frozen=True)
class Op:
    kind: str                     # put | copy | invalidate
    key: str = ""
    src: str = ""                 # local file (put) or source key (copy)
    content_type: str = ""
    cache_control: str = ""
    sha256: str = ""
    overwrite: bool = False       # versioned release objects are NEVER overwritten

    def line(self) -> str:
        if self.kind == "put":
            return f"PUT        {self.key}   <- {self.src}   sha256={self.sha256[:12]}...   {self.cache_control}"
        if self.kind == "copy":
            return f"COPY       {self.key}   <- {self.src} (server side, same bytes)"
        return f"INVALIDATE {self.key}"


def _put(root: Path, key: str, content_type: str, cache: str, overwrite: bool) -> Op:
    f = root / key
    digest, _ = M.sha256_file(f)
    return Op("put", key, str(f), content_type, cache, digest, overwrite)


def plan_upload(root: Path, keys: dict[str, bytes], *, require_authenticode: bool = True) -> list[Op]:
    root = Path(root)
    payload = guard.check_release_for_upload(root, keys, require_authenticode=require_authenticode)
    if payload["channel"] == "stable" and payload.get("production_licensing") is not True:
        raise guard.PublishRefused("Stable upload requires a signed manifest from a production-licensing build.")
    base = f"releases/v{payload['version']}"
    ops = [_put(root, f"{base}/{M.INSTALLER_NAME}", "application/octet-stream", IMMUTABLE, False),
           _put(root, f"{base}/manifest.json", "application/json", IMMUTABLE, False)]
    chan = {"stable": "channels/latest-stable.json", "beta": "channels/beta.json"}[payload["channel"]]
    if (root / chan).is_file():                          # channel file LAST: it must never point at an object that is not there yet
        _check_channel_file(root / chan, keys, payload)
        ops.append(_put(root, chan, "application/json", SHORT, True))
    for op in ops:
        if not guard.is_allowed_key(op.key):
            raise guard.PublishRefused(f"key not on the upload list: {op.key}")
    return ops


def _check_channel_file(path: Path, keys, release_payload: dict) -> dict:
    try:
        cp = V.verify_manifest_document(path.read_bytes(), keys, allow_fake=True)
    except V.UpdateError as exc:
        raise guard.PublishRefused(f"channel file does not verify ({exc.code})") from None
    if cp["version"] != release_payload["version"] or cp["installer"] != release_payload["installer"]:
        raise guard.PublishRefused("channel file points at a different installer than the release folder")
    return cp


def plan_promote(root: Path, keys: dict[str, bytes], key, kid: str, *, to_channel: str = "stable", allow_rollback: bool = False,
                 require_authenticode: bool = True) -> list[Op]:
    """beta -> stable: re-sign the SAME installer description for the new channel. The release folder must pass every upload check."""
    root = Path(root)
    if to_channel not in V.CHANNELS:
        raise guard.PublishRefused("unknown channel")
    payload = guard.check_release_for_upload(root, keys, require_authenticode=require_authenticode)
    if to_channel == "stable" and payload.get("production_licensing") is not True:
        raise guard.PublishRefused("Stable promotion requires a signed manifest from a production-licensing build.")
    name = {"stable": "channels/latest-stable.json", "beta": "channels/beta.json"}[to_channel]
    existing = root / name
    if existing.is_file() and not allow_rollback:
        try:
            cur = V.verify_manifest_document(existing.read_bytes(), keys, allow_fake=True)
            if V.parse_version(payload["version"]) < V.parse_version(cur["version"]):
                raise guard.PublishRefused(f"{name} already points at {cur['version']}; promoting {payload['version']} is a downgrade (use --allow-rollback)")
        except V.UpdateError:
            raise guard.PublishRefused(f"existing {name} does not verify; refusing to replace it blindly") from None
    new_payload = dict(payload, channel=to_channel)
    doc = signing.sign_payload(new_payload, key, kid)
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ops = [_put(root, name, "application/json", SHORT, True)]
    base = f"releases/v{payload['version']}"
    if to_channel == "stable":
        # the website's Download button always points at download/Medverse_Setup.exe: same bytes, server-side copy
        ops.append(Op("copy", "download/Medverse_Setup.exe", f"{base}/{M.INSTALLER_NAME}", "application/octet-stream", SHORT, payload["installer"]["sha256"], True))
        ops.append(Op("invalidate", "/download/Medverse_Setup.exe"))
    ops.append(Op("invalidate", "/" + name))
    return ops


def print_plan(ops: list[Op], *, execute: bool, out=print) -> None:
    out("== " + ("EXECUTING against AWS" if execute else "DRY RUN: nothing is sent anywhere (add --execute for a real run)") + " ==")
    for op in ops:
        out(("  " if not execute else "  >> ") + op.line())


def execute_plan(ops: list[Op], s3, cloudfront, bucket: str, distribution_id: str | None) -> None:
    """s3 / cloudfront are boto3 clients (fakes in tests). Re-checks every key against the allowlist right before sending."""
    for op in ops:
        if op.kind in ("put", "copy") and not guard.is_allowed_key(op.key):
            raise guard.PublishRefused(f"key not on the upload list: {op.key}")
        if op.kind == "put":
            if not op.overwrite and _exists(s3, bucket, op.key):
                raise guard.PublishRefused(f"{op.key} already exists; released versions are immutable")
            with open(op.src, "rb") as fh:
                s3.put_object(Bucket=bucket, Key=op.key, Body=fh, ContentType=op.content_type, CacheControl=op.cache_control,
                              Metadata={"sha256": op.sha256})
        elif op.kind == "copy":
            s3.copy_object(Bucket=bucket, Key=op.key, CopySource={"Bucket": bucket, "Key": op.src}, ContentType=op.content_type,
                           CacheControl=op.cache_control, MetadataDirective="REPLACE", Metadata={"sha256": op.sha256})
        elif op.kind == "invalidate" and cloudfront is not None and distribution_id:
            import time
            cloudfront.create_invalidation(DistributionId=distribution_id, InvalidationBatch={
                "Paths": {"Quantity": 1, "Items": [op.key]}, "CallerReference": f"{op.key}-{time.time()}"})


def _exists(s3, bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except Exception as exc:  # botocore ClientError 404
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            return False
        raise
