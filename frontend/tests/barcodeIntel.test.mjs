import assert from "node:assert/strict";
import test from "node:test";
import { classifyScannedCode, ScanDebouncer } from "../src/lib/barcodeIntel.ts";

test("classifyScannedCode distinguishes UPI, URLs, pairing QRs, GS1, and standard barcodes", () => {
  assert.equal(classifyScannedCode("upi://pay?pa=shop@upi").classification, "upi_payment");
  assert.equal(classifyScannedCode("https://example.com/offer").classification, "url");
  const pair = classifyScannedCode("https://192.168.1.50:5174/mobile-scanner?session=s1&token=t1");
  assert.equal(pair.classification, "pairing_qr");
  assert.equal(pair.pairingParams?.sessionId, "s1");

  const gs1 = classifyScannedCode("https://id.gs1.org/01/08901234567893/10/B123/17/271231");
  assert.equal(gs1.classification, "gs1_pharma");
  assert.equal(gs1.batchNo, "B123");
  assert.equal(gs1.expiryDate, "2027-12-31");

  assert.equal(classifyScannedCode("8901234567893").classification, "product");
});

test("ScanDebouncer prevents continuous duplicate detections and allows re-scan after debounce or release", () => {
  const debouncer = new ScanDebouncer(1500, 600);
  assert.equal(debouncer.shouldAccept("8901234567893", 1000), true);
  // Same barcode held in front of camera 100ms later -> blocked
  assert.equal(debouncer.shouldAccept("8901234567893", 1100), false);
  // Different barcode -> immediately accepted
  assert.equal(debouncer.shouldAccept("8900000000001", 1200), true);
  // Same barcode again after > 1500ms -> accepted
  assert.equal(debouncer.shouldAccept("8900000000001", 2800), true);
});
