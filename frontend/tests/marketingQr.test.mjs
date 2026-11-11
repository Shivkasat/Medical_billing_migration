import test from "node:test";
import assert from "node:assert/strict";
import { generateQr } from "../src/marketing/qr.ts";
import {
  buildQrPayload,
  buildVCard,
  CARD_TEMPLATES,
  DEFAULT_CARD_PROFILE,
  wrapText,
} from "../src/marketing/types.ts";

test("10 distinct pharmacy business card templates are defined", () => {
  assert.equal(CARD_TEMPLATES.length, 10);
  const ids = new Set(CARD_TEMPLATES.map((t) => t.id));
  assert.equal(ids.size, 10);
});

test("wrapText wraps long addresses cleanly within maxLines", () => {
  const lines = wrapText(
    "Shop No 14, Ground Floor, Near City Care Hospital, Station Road, Pune 411001",
    36,
    2,
  );
  assert.equal(lines.length, 2);
  assert.ok(lines[0].length <= 36);
  assert.ok(lines[1].length <= 37); // allows trailing ellipsis
});

test("buildQrPayload builds WhatsApp, website, vCard, and custom payloads", () => {
  const base = { ...DEFAULT_CARD_PROFILE, shopName: "MedPlus Care", whatsapp: "9876543210", website: "medplus.in" };
  const wa = buildQrPayload({ ...base, qrMode: "whatsapp" });
  assert.ok(wa.data.startsWith("https://wa.me/919876543210?text="));
  const web = buildQrPayload({ ...base, qrMode: "website" });
  assert.equal(web.data, "https://medplus.in");
  const vcf = buildQrPayload({ ...base, qrMode: "vcard" });
  assert.ok(vcf.data.includes("BEGIN:VCARD"));
  assert.ok(buildVCard(base).includes("ORG:MedPlus Care"));
  const custom = buildQrPayload({ ...base, qrMode: "custom", customQrUrl: "https://maps.google.com/?q=1" });
  assert.equal(custom.data, "https://maps.google.com/?q=1");
});

test("generateQr creates valid finder patterns and SVG path for URLs and vCards", () => {
  for (const input of [
    "https://wa.me/919876543210?text=Hello",
    buildVCard({ ...DEFAULT_CARD_PROFILE, ownerName: "Dr. Mehta", phone: "+91 98765 43210", dlNumber: "MH-20B-123" }),
  ]) {
    const qr = generateQr(input);
    const n = qr.size;
    assert.ok(n >= 21 && n <= 57);
    assert.equal(qr.modules.length, n);
    assert.equal(qr.modules[0].length, n);
    assert.ok(qr.path.startsWith("M"));
    // Top-left, top-right, bottom-left finder centers must be dark
    assert.equal(qr.modules[3][3], true);
    assert.equal(qr.modules[3][n - 4], true);
    assert.equal(qr.modules[n - 4][3], true);
    // Dark module at (n - 8, 8)
    assert.equal(qr.modules[n - 8][8], true);
  }
});
