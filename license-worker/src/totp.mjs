function base32Bytes(text) {
  if (!/^[A-Z2-7]{16,128}$/.test(text)) throw new Error("Invalid TOTP secret");
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let value = 0;
  let bits = 0;
  const bytes = [];
  for (const character of text) {
    value = (value << 5) | alphabet.indexOf(character);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((value >> bits) & 255);
    }
  }
  return new Uint8Array(bytes);
}

export async function totpAt(secret, step) {
  const key = await crypto.subtle.importKey(
    "raw", base32Bytes(secret), { name: "HMAC", hash: "SHA-1" }, false, ["sign"],
  );
  const counter = new Uint8Array(8);
  new DataView(counter.buffer).setBigUint64(0, BigInt(step));
  const signature = new Uint8Array(await crypto.subtle.sign("HMAC", key, counter));
  const offset = signature[signature.length - 1] & 15;
  const number = new DataView(signature.buffer).getUint32(offset) & 0x7fffffff;
  return String(number % 1000000).padStart(6, "0");
}

export async function verifyTotp(secret, code, lastStep, now = Date.now()) {
  if (typeof code !== "string" || !/^[0-9]{6}$/.test(code)) return null;
  const current = Math.floor(now / 30000);
  for (const step of [current, current - 1, current + 1]) {
    if (lastStep != null && step <= lastStep) continue;
    if (await totpAt(secret, step) === code) return step;
  }
  return null;
}
