# Signing keys, custody and rotation (ADR D7)

## 1. What exists
* **Licence signing key** (this server): Ed25519. Signs licence tokens and the key-set statement.
* **Update-manifest key** (step S6a): a DIFFERENT Ed25519 key pair, held by the release pipeline. This server never loads it: `KeyRegistry` refuses a public key file whose `purpose` is not `licence`, and signatures use different domain prefixes (`medverse-licence-v1\0`, `medverse-keyset-v1\0`, later `medverse-update-v1\0`). Compromise of one key does not let anyone forge the other kind of document.
* Only PUBLIC keys leave the cloud: `keys/license_public_keys.json` (committed, public) is embedded in the desktop app.

## 2. What I checked about AWS (13 Nov 2026, AWS documentation, not by calling AWS)
* **AWS KMS supports Ed25519.** Key spec `ECC_NIST_EDWARDS25519` ("ed25519", signing and verification only). Signing algorithms: `ED25519_SHA_512` (pure Ed25519; requires `MessageType=RAW`) and `ED25519_PH_SHA_512` (HashEdDSA; requires `MessageType=DIGEST`). `Sign` accepts a message of 0 to 4096 bytes. This server uses `ED25519_SHA_512` + `RAW`, so the signature is plain RFC 8032 Ed25519 and `cryptography` verifies it on the desktop. Our signed input is about 700 bytes, far below 4096 (a test refuses larger input).
* **Secrets Manager does not do Ed25519 itself.** It only stores a secret (string or binary, up to 65,536 bytes per version). Using it means the private seed is read into the server's memory and signing happens in Python. It works, but the private key is then in process memory.
* **Automatic rotation is not available for asymmetric KMS keys** (AWS: automatic rotation is only for symmetric encryption keys). Rotation of this key is therefore a manual, planned operation (section 4).
* NOT verified: that the key spec is offered in the region you choose (Q3), KMS request quotas/latency for asymmetric `Sign`, prices. Check these before deciding the region. Whether `boto3` in your pinned version knows `ECC_NIST_EDWARDS25519` (any recent version should) is also unverified here: no AWS access in the sandbox, the KMS code is tested only against a fake client.

**Recommendation: KMS `ECC_NIST_EDWARDS25519` for production.** The private key never exists outside KMS, every signature appears in CloudTrail, and the application role gets only `kms:Sign` and `kms:GetPublicKey` on that one key (no `kms:ScheduleKeyDeletion`, no `kms:CreateGrant`). Secrets Manager is the fallback when KMS is not an option in the region, and the `env` signer is for development and tests.

## 3. Creating the production key (nothing here was run)
```
aws kms create-key --key-spec ECC_NIST_EDWARDS25519 --key-usage SIGN_VERIFY --description "Medverse licence signing"
aws kms create-alias --alias-name alias/medverse-licence-signing --target-key-id <key-id>
# public key -> file for the desktop app:
aws kms get-public-key --key-id alias/medverse-licence-signing --query PublicKey --output text   # DER (SPKI), base64
```
Then add the key to the public key file. The command converts the KMS DER format to the raw 32 bytes itself:
`python -m license_server.cli public-key-add --kid lic-2026-1 --public-key-spki-b64 <the base64 DER from get-public-key> --status active --environment prod`.
On start the server compares the KMS public key with the file and signs a probe; a wrong alias, wrong kid or a swapped key stops the server with `ConfigError` (tests: `test_keys.py`).
Generate a DEV key pair with `python -m license_server.cli gen-keypair --kid lic-dev-2 --out-dir C:\secrets` (refuses any folder inside the repository, writes the seed with mode 0600, prints only the public key).

## 4. Rotation plan (list of accepted keys)
Each public key has a `kid` (in every token header) and a status: `active` (signs now, exactly one), `next` (published to apps but not signing yet), `retiring` (still accepted, no longer signs).
The desktop embeds the whole list and accepts any listed `kid`.

1. **Prepare.** Create the new key (`lic-2027-1`). Add its public key as `next`. Ship a desktop release whose embedded list contains both keys. The server still signs with the old key.
2. **Wait** until the fleet has the release (S7 dashboard shows installed versions). Rule of thumb: until no install older than that release has refreshed for one `offline_grace_days` period.
3. **Switch.** `public-key-add ... --status active` for the new key (the old one becomes `retiring` automatically), point `LICENSE_KMS_KEY_ID` / `LICENSE_KEY_ID` at the new key, restart. New tokens carry the new `kid`; old tokens still verify.
4. **Retire.** After every install has refreshed once (tokens are re-issued on each refresh), remove the old key from the list in a later desktop release. Tokens signed by it are then refused (`unknown_kid`).
5. **Compromise (emergency).** A leaked licence key lets an attacker mint licences, not update packages. Create a new key, ship a desktop release that no longer lists the old key, switch the server, and re-issue licences by refresh. Installs that have not updated keep accepting the old key until they update: the updater (S6a) must be able to force a minimum version.
6. **In-band hint (optional).** `GET /v1/keys` returns a statement signed by the active key. An install that trusts only the old key can accept a statement signed by the old key and learn the new key without a new release. It does NOT help after a compromise (the attacker could sign a statement too), so the desktop should treat it as a convenience and show the learned key in diagnostics. S3b decides whether to honour it.

The shipped file `keys/license_public_keys.json` holds `lic-dev-1` marked `"environment": "dev"`. A server started with `LICENSE_ENV=prod` refuses a dev file.
The private half of `lic-dev-1` was generated in the build sandbox and is NOT delivered: for your own local activation test create your own dev key pair (section 3, last paragraph) and add it as `active`.
