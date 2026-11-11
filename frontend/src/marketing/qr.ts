/**
 * Self-contained ISO/IEC 18004 QR Code generator (Versions 1-10, ECC Level M, Byte mode).
 * Zero external dependencies and 100% offline-safe so business cards render crisp SVG QR codes
 * and export cleanly to high-DPI PNG without CORS/network issues.
 */

interface VersionSpec {
  version: number;
  size: number;
  dataCodewords: number;
  ecPerBlock: number;
  blocksGroup1: number;
  dataPerBlock1: number;
  blocksGroup2: number;
  dataPerBlock2: number;
  align: readonly number[];
}

const SPECS: readonly VersionSpec[] = [
  { version: 1, size: 21, dataCodewords: 16, ecPerBlock: 10, blocksGroup1: 1, dataPerBlock1: 16, blocksGroup2: 0, dataPerBlock2: 0, align: [] },
  { version: 2, size: 25, dataCodewords: 28, ecPerBlock: 16, blocksGroup1: 1, dataPerBlock1: 28, blocksGroup2: 0, dataPerBlock2: 0, align: [6, 18] },
  { version: 3, size: 29, dataCodewords: 44, ecPerBlock: 26, blocksGroup1: 1, dataPerBlock1: 44, blocksGroup2: 0, dataPerBlock2: 0, align: [6, 22] },
  { version: 4, size: 33, dataCodewords: 64, ecPerBlock: 18, blocksGroup1: 2, dataPerBlock1: 32, blocksGroup2: 0, dataPerBlock2: 0, align: [6, 26] },
  { version: 5, size: 37, dataCodewords: 86, ecPerBlock: 24, blocksGroup1: 2, dataPerBlock1: 43, blocksGroup2: 0, dataPerBlock2: 0, align: [6, 30] },
  { version: 6, size: 41, dataCodewords: 108, ecPerBlock: 16, blocksGroup1: 4, dataPerBlock1: 27, blocksGroup2: 0, dataPerBlock2: 0, align: [6, 34] },
  { version: 7, size: 45, dataCodewords: 124, ecPerBlock: 18, blocksGroup1: 4, dataPerBlock1: 31, blocksGroup2: 0, dataPerBlock2: 0, align: [6, 22, 38] },
  { version: 8, size: 49, dataCodewords: 154, ecPerBlock: 22, blocksGroup1: 2, dataPerBlock1: 38, blocksGroup2: 2, dataPerBlock2: 39, align: [6, 24, 42] },
  { version: 9, size: 53, dataCodewords: 182, ecPerBlock: 22, blocksGroup1: 3, dataPerBlock1: 36, blocksGroup2: 2, dataPerBlock2: 37, align: [6, 26, 46] },
  { version: 10, size: 57, dataCodewords: 216, ecPerBlock: 26, blocksGroup1: 4, dataPerBlock1: 43, blocksGroup2: 1, dataPerBlock2: 44, align: [6, 28, 50] },
];

// GF(256) with primitive polynomial 0x11D
const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
{
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) GF_EXP[i] = GF_EXP[i - 255];
}

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGeneratorPoly(degree: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i++) {
    const next = new Uint8Array(poly.length + 1);
    const factor = GF_EXP[i];
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], factor);
    }
    poly = next;
  }
  return poly;
}

function rsRemainder(data: Uint8Array, ecCount: number): Uint8Array {
  const gen = rsGeneratorPoly(ecCount);
  const res = new Uint8Array(data.length + ecCount);
  res.set(data);
  for (let i = 0; i < data.length; i++) {
    const coef = res[i];
    if (coef === 0) continue;
    for (let j = 0; j < gen.length; j++) {
      res[i + j] ^= gfMul(gen[j], coef);
    }
  }
  return res.slice(data.length);
}

function encodeUtf8(text: string): Uint8Array {
  return new TextEncoder().encode(text);
}

function chooseVersion(byteLen: number): VersionSpec {
  for (const s of SPECS) {
    const countBits = s.version <= 9 ? 8 : 16;
    const capBytes = Math.floor((s.dataCodewords * 8 - 4 - countBits) / 8);
    if (byteLen <= capBytes) return s;
  }
  return SPECS[SPECS.length - 1];
}

function buildCodewords(bytes: Uint8Array, spec: VersionSpec): number[] {
  const countBits = spec.version <= 9 ? 8 : 16;
  const maxBytes = Math.floor((spec.dataCodewords * 8 - 4 - countBits) / 8);
  const payload = bytes.slice(0, maxBytes);

  const bits: number[] = [];
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1);
  };

  // Mode 0100 (Byte)
  pushBits(0b0100, 4);
  pushBits(payload.length, countBits);
  for (const b of payload) pushBits(b, 8);

  const totalBits = spec.dataCodewords * 8;
  const term = Math.min(4, totalBits - bits.length);
  pushBits(0, term);
  while (bits.length % 8 !== 0) bits.push(0);

  const data: number[] = [];
  for (let i = 0; i < bits.length; i += 8) {
    let byte = 0;
    for (let j = 0; j < 8; j++) byte = (byte << 1) | bits[i + j];
    data.push(byte);
  }
  const pads = [0xec, 0x11];
  let pi = 0;
  while (data.length < spec.dataCodewords) {
    data.push(pads[pi % 2]);
    pi++;
  }

  // Split into RS blocks
  const dataBlocks: Uint8Array[] = [];
  const ecBlocks: Uint8Array[] = [];
  let offset = 0;
  for (let i = 0; i < spec.blocksGroup1; i++) {
    const block = new Uint8Array(data.slice(offset, offset + spec.dataPerBlock1));
    offset += spec.dataPerBlock1;
    dataBlocks.push(block);
    ecBlocks.push(rsRemainder(block, spec.ecPerBlock));
  }
  for (let i = 0; i < spec.blocksGroup2; i++) {
    const block = new Uint8Array(data.slice(offset, offset + spec.dataPerBlock2));
    offset += spec.dataPerBlock2;
    dataBlocks.push(block);
    ecBlocks.push(rsRemainder(block, spec.ecPerBlock));
  }

  const out: number[] = [];
  const maxDataLen = Math.max(spec.dataPerBlock1, spec.dataPerBlock2);
  for (let i = 0; i < maxDataLen; i++) {
    for (const blk of dataBlocks) if (i < blk.length) out.push(blk[i]);
  }
  for (let i = 0; i < spec.ecPerBlock; i++) {
    for (const blk of ecBlocks) out.push(blk[i]);
  }
  return out;
}

function makeMatrix(size: number): (boolean | null)[][] {
  return Array.from({ length: size }, () => Array<boolean | null>(size).fill(null));
}

function placeFinder(grid: (boolean | null)[][], locked: boolean[][], r0: number, c0: number) {
  const n = grid.length;
  for (let dr = -1; dr <= 7; dr++) {
    for (let dc = -1; dc <= 7; dc++) {
      const r = r0 + dr;
      const c = c0 + dc;
      if (r < 0 || r >= n || c < 0 || c >= n) continue;
      const isBorder = dr === -1 || dr === 7 || dc === -1 || dc === 7;
      const isOuter = dr === 0 || dr === 6 || dc === 0 || dc === 6;
      const isCenter = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
      grid[r][c] = !isBorder && (isOuter || isCenter);
      locked[r][c] = true;
    }
  }
}

function placeAlignment(grid: (boolean | null)[][], locked: boolean[][], cr: number, cc: number) {
  for (let dr = -2; dr <= 2; dr++) {
    for (let dc = -2; dc <= 2; dc++) {
      const dark = Math.abs(dr) === 2 || Math.abs(dc) === 2 || (dr === 0 && dc === 0);
      grid[cr + dr][cc + dc] = dark;
      locked[cr + dr][cc + dc] = true;
    }
  }
}

function bchFormat(mask: number): number {
  // ECC Level M = 00
  const data = (0b00 << 3) | mask;
  let d = data << 10;
  const poly = 0b10100110111;
  for (let i = 14; i >= 10; i--) {
    if ((d >>> i) & 1) d ^= poly << (i - 10);
  }
  return ((data << 10) | d) ^ 0b101010000010010;
}

function bchVersion(version: number): number {
  let d = version << 12;
  const poly = 0b1111100100101;
  for (let i = 17; i >= 12; i--) {
    if ((d >>> i) & 1) d ^= poly << (i - 12);
  }
  return (version << 12) | d;
}

function applyMaskAndFormat(
  base: (boolean | null)[][],
  locked: boolean[][],
  version: number,
  mask: number,
): boolean[][] {
  const n = base.length;
  const m = base.map((row, r) =>
    row.map((val, c) => {
      const bit = !!val;
      if (locked[r][c]) return bit;
      let flip = false;
      switch (mask) {
        case 0: flip = (r + c) % 2 === 0; break;
        case 1: flip = r % 2 === 0; break;
        case 2: flip = c % 3 === 0; break;
        case 3: flip = (r + c) % 3 === 0; break;
        case 4: flip = (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0; break;
        case 5: flip = ((r * c) % 2) + ((r * c) % 3) === 0; break;
        case 6: flip = (((r * c) % 2) + ((r * c) % 3)) % 2 === 0; break;
        case 7: flip = (((r + c) % 2) + ((r * c) % 3)) % 2 === 0; break;
      }
      return flip ? !bit : bit;
    }),
  );

  // Format bits (15 bits, MSB=14 at top-left edge)
  const fmt = bchFormat(mask);
  for (let i = 0; i <= 5; i++) m[8][i] = !!((fmt >>> (14 - i)) & 1);
  m[8][7] = !!((fmt >>> 8) & 1);
  m[8][8] = !!((fmt >>> 7) & 1);
  m[7][8] = !!((fmt >>> 6) & 1);
  for (let i = 0; i <= 5; i++) m[5 - i][8] = !!((fmt >>> (5 - i)) & 1);

  for (let i = 0; i <= 6; i++) m[n - 1 - i][8] = !!((fmt >>> (14 - i)) & 1);
  for (let i = 0; i <= 7; i++) m[8][n - 8 + i] = !!((fmt >>> (7 - i)) & 1);

  // Version bits for version >= 7
  if (version >= 7) {
    const ver = bchVersion(version);
    for (let i = 0; i < 18; i++) {
      const bit = !!((ver >>> i) & 1);
      const a = Math.floor(i / 3);
      const b = i % 3;
      m[a][n - 11 + b] = bit;
      m[n - 11 + b][a] = bit;
    }
  }
  return m;
}

function penaltyScore(m: boolean[][]): number {
  const n = m.length;
  let score = 0;

  // Rule 1: 5+ consecutive modules in row or col
  for (let r = 0; r < n; r++) {
    let run = 1;
    for (let c = 1; c < n; c++) {
      if (m[r][c] === m[r][c - 1]) {
        run++;
        if (run === 5) score += 3;
        else if (run > 5) score += 1;
      } else run = 1;
    }
  }
  for (let c = 0; c < n; c++) {
    let run = 1;
    for (let r = 1; r < n; r++) {
      if (m[r][c] === m[r - 1][c]) {
        run++;
        if (run === 5) score += 3;
        else if (run > 5) score += 1;
      } else run = 1;
    }
  }

  // Rule 2: 2x2 blocks
  for (let r = 0; r < n - 1; r++) {
    for (let c = 0; c < n - 1; c++) {
      const v = m[r][c];
      if (v === m[r][c + 1] && v === m[r + 1][c] && v === m[r + 1][c + 1]) score += 3;
    }
  }

  // Rule 3: finder-like pattern 1011101 with 4 light modules on either side
  const matchPattern = (line: boolean[]) => {
    for (let i = 0; i <= n - 11; i++) {
      const a =
        line[i] && !line[i + 1] && line[i + 2] && line[i + 3] && line[i + 4] && !line[i + 5] && line[i + 6] &&
        !line[i + 7] && !line[i + 8] && !line[i + 9] && !line[i + 10];
      const b =
        !line[i] && !line[i + 1] && !line[i + 2] && !line[i + 3] &&
        line[i + 4] && !line[i + 5] && line[i + 6] && line[i + 7] && line[i + 8] && !line[i + 9] && line[i + 10];
      if (a || b) score += 40;
    }
  };
  for (let r = 0; r < n; r++) matchPattern(m[r]);
  for (let c = 0; c < n; c++) matchPattern(m.map((row) => row[c]));

  // Rule 4: dark ratio
  let dark = 0;
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (m[r][c]) dark++;
  const pct = (dark * 100) / (n * n);
  score += Math.floor(Math.abs(pct - 50) / 5) * 10;

  return score;
}

export interface QrMatrix {
  size: number;
  modules: boolean[][];
  path: string;
}

/** Generates a scannable QR code matrix and a single SVG path string `d` in module coordinates (0..size). */
export function generateQr(text: string): QrMatrix {
  const bytes = encodeUtf8(text || "https://wa.me/");
  const spec = chooseVersion(bytes.length);
  const n = spec.size;
  const grid = makeMatrix(n);
  const locked = Array.from({ length: n }, () => Array<boolean>(n).fill(false));

  placeFinder(grid, locked, 0, 0);
  placeFinder(grid, locked, 0, n - 7);
  placeFinder(grid, locked, n - 7, 0);

  for (const r of spec.align) {
    for (const c of spec.align) {
      if (grid[r][c] === null) placeAlignment(grid, locked, r, c);
    }
  }

  for (let i = 8; i < n - 8; i++) {
    if (grid[6][i] === null) {
      grid[6][i] = i % 2 === 0;
      locked[6][i] = true;
    }
    if (grid[i][6] === null) {
      grid[i][6] = i % 2 === 0;
      locked[i][6] = true;
    }
  }

  // Dark module
  grid[n - 8][8] = true;
  locked[n - 8][8] = true;

  // Reserve format info cells
  for (let i = 0; i <= 8; i++) {
    if (!locked[8][i]) locked[8][i] = true;
    if (!locked[i][8]) locked[i][8] = true;
  }
  for (let i = n - 8; i < n; i++) {
    if (!locked[8][i]) locked[8][i] = true;
    if (!locked[i][8]) locked[i][8] = true;
  }

  // Reserve version info cells (V7+)
  if (spec.version >= 7) {
    for (let i = 0; i < 6; i++) {
      for (let j = n - 11; j < n - 8; j++) {
        locked[i][j] = true;
        locked[j][i] = true;
      }
    }
  }

  const codewords = buildCodewords(bytes, spec);
  const bitStream: boolean[] = [];
  for (const cw of codewords) {
    for (let b = 7; b >= 0; b--) bitStream.push(!!((cw >>> b) & 1));
  }

  let bitIdx = 0;
  let dirUp = true;
  for (let col = n - 1; col > 0; col -= 2) {
    if (col === 6) col--;
    for (let step = 0; step < n; step++) {
      const r = dirUp ? n - 1 - step : step;
      for (let dc = 0; dc < 2; dc++) {
        const c = col - dc;
        if (locked[r][c]) continue;
        grid[r][c] = bitIdx < bitStream.length ? bitStream[bitIdx++] : false;
      }
    }
    dirUp = !dirUp;
  }

  let bestMask = 0;
  let bestScore = Infinity;
  let bestMatrix: boolean[][] = [];
  for (let mask = 0; mask < 8; mask++) {
    const candidate = applyMaskAndFormat(grid, locked, spec.version, mask);
    const sc = penaltyScore(candidate);
    if (sc < bestScore) {
      bestScore = sc;
      bestMask = mask;
      bestMatrix = candidate;
    }
  }
  void bestMask;

  // Merge contiguous horizontal runs per row into compact SVG rect subpaths
  const segments: string[] = [];
  for (let r = 0; r < n; r++) {
    let c = 0;
    while (c < n) {
      if (!bestMatrix[r][c]) {
        c++;
        continue;
      }
      const start = c;
      while (c < n && bestMatrix[r][c]) c++;
      segments.push(`M${start},${r}h${c - start}v1h-${c - start}z`);
    }
  }

  return { size: n, modules: bestMatrix, path: segments.join("") };
}
