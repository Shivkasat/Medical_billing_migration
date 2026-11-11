import { useMemo } from "react";
import { generateQr } from "./qr";
import {
  buildQrPayload,
  type CardProfile,
  type CardTemplateId,
  wrapText,
} from "./types";

interface Props {
  templateId: CardTemplateId;
  profile: CardProfile;
  side?: "front" | "back";
  idPrefix?: string;
  className?: string;
  svgRef?: React.Ref<SVGSVGElement>;
}

const FONT_SANS = "'Segoe UI', 'Inter', system-ui, -apple-system, sans-serif";
const FONT_SERIF = "Georgia, 'Playfair Display', 'Times New Roman', serif";
const FONT_MONO = "'Consolas', 'Courier New', monospace";

function fitFontSize(text: string, base: number, min: number, threshold: number): number {
  const len = (text || "").trim().length;
  if (len <= threshold) return base;
  const reduced = base - (len - threshold) * 1.15;
  return Math.max(min, Math.round(reduced));
}

// Clean 24x24 vector icon paths (scaled via transform)
const ICONS = {
  phone: "M6.62 10.79a15.05 15.05 0 006.59 6.59l2.2-2.2a1 1 0 011.01-.24c1.12.37 2.33.57 3.58.57a1 1 0 011 1V20a1 1 0 01-1 1C10.61 21 3 13.39 3 4a1 1 0 011-1h3.5a1 1 0 011 1c0 1.25.2 2.46.57 3.58a1 1 0 01-.25 1.01l-2.2 2.2z",
  whatsapp: "M12 2a10 10 0 00-8.54 15.2L2 22l4.94-1.3A10 10 0 1012 2zm5.47 14.12c-.23.65-1.34 1.24-1.85 1.31-.48.07-1.09.1-1.76-.11-.41-.13-.93-.3-1.6-.59-2.81-1.21-4.65-4.05-4.79-4.24-.14-.19-1.15-1.53-1.15-2.92s.72-2.07.98-2.35c.26-.28.56-.35.75-.35h.54c.17 0 .41-.07.64.49.23.56.79 1.94.86 2.08.07.14.12.31.02.5-.09.19-.14.31-.28.47-.14.17-.29.37-.42.5-.14.14-.29.29-.12.57.17.28.74 1.22 1.59 1.97 1.09.97 2.01 1.27 2.29 1.41.28.14.45.12.61-.07.17-.19.71-.82.9-1.1.19-.28.38-.23.64-.14.26.09 1.66.78 1.94.92.28.14.47.21.54.33.07.12.07.68-.16 1.33z",
  pin: "M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5a2.5 2.5 0 110-5 2.5 2.5 0 010 5z",
  mail: "M20 4H4a2 2 0 00-2 2v12a2 2 0 002 2h16a2 2 0 002-2V6a2 2 0 00-2-2zm0 4l-8 5-8-5V6l8 5 8-5v2z",
  globe: "M12 2a10 10 0 100 20 10 10 0 000-20zm6.93 6h-2.95a15.65 15.65 0 00-1.38-3.56A8.03 8.03 0 0118.93 8zM12 4.04c.83 1.2 1.48 2.53 1.91 3.96h-3.82c.43-1.43 1.08-2.76 1.91-3.96zM4.26 14C4.1 13.36 4 12.69 4 12s.1-1.36.26-2h3.38c-.08.66-.14 1.32-.14 2s.06 1.34.14 2H4.26zm.82 2h2.95c.32 1.25.78 2.45 1.38 3.56A7.99 7.99 0 015.08 16zm2.95-8H5.08a7.99 7.99 0 014.33-3.56A15.65 15.65 0 008.03 8zM12 19.96c-.83-1.2-1.48-2.53-1.91-3.96h3.82c-.43 1.43-1.08 2.76-1.91 3.96zM14.34 14H9.66c-.09-.66-.16-1.32-.16-2s.07-1.35.16-2h4.68c.09.65.16 1.32.16 2s-.07 1.34-.16 2zm.25 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95a8.03 8.03 0 01-4.33 3.56zM16.36 14c.08-.66.14-1.32.14-2s-.06-1.34-.14-2h3.38c.16.64.26 1.31.26 2s-.1 1.36-.26 2h-3.38z",
  clock: "M12 2a10 10 0 100 20 10 10 0 000-20zm1 11h-4.5v-1.5H11.5V6.5H13V13z",
  check: "M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41L9 16.17z",
  shield: "M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3zm-1 14l-3.5-3.5 1.41-1.41L11 13.17l4.59-4.58L17 10l-6 6z",
};

function SvgIcon({ d, x, y, size = 18, color }: { d: string; x: number; y: number; size?: number; color: string }) {
  const s = size / 24;
  return (
    <g transform={`translate(${x}, ${y}) scale(${s})`}>
      <path d={d} fill={color} />
    </g>
  );
}

function QrBlock({
  x,
  y,
  boxSize,
  qrPath,
  qrModules,
  label,
  fg = "#0F172A",
  bg = "#FFFFFF",
  border,
  labelColor,
}: {
  x: number;
  y: number;
  boxSize: number;
  qrPath: string;
  qrModules: number;
  label?: string;
  fg?: string;
  bg?: string;
  border?: string;
  labelColor?: string;
}) {
  const pad = 12;
  const inner = boxSize - pad * 2;
  const scale = inner / qrModules;
  return (
    <g transform={`translate(${x}, ${y})`}>
      <rect
        x={0}
        y={0}
        width={boxSize}
        height={boxSize}
        rx={12}
        fill={bg}
        stroke={border ?? "none"}
        strokeWidth={border ? 2 : 0}
      />
      <g transform={`translate(${pad}, ${pad}) scale(${scale})`}>
        <path d={qrPath} fill={fg} shapeRendering="crispEdges" />
      </g>
      {label && (
        <text
          x={boxSize / 2}
          y={boxSize + 18}
          textAnchor="middle"
          fontSize={10.5}
          fontWeight={700}
          letterSpacing="1.1"
          fontFamily={FONT_SANS}
          fill={labelColor ?? fg}
        >
          {label}
        </text>
      )}
    </g>
  );
}

function LogoOrEmblem({
  logoDataUrl,
  x,
  y,
  size,
  bg,
  fg,
  border,
  clipId,
  variant = "cross",
  initials,
}: {
  logoDataUrl: string | null;
  x: number;
  y: number;
  size: number;
  bg: string;
  fg: string;
  border?: string;
  clipId: string;
  variant?: "cross" | "rx" | "leaf" | "heart";
  initials?: string;
}) {
  const cx = x + size / 2;
  const cy = y + size / 2;
  const r = size * 0.22;

  if (logoDataUrl) {
    return (
      <g>
        <defs>
          <clipPath id={clipId}>
            <rect x={x} y={y} width={size} height={size} rx={r} />
          </clipPath>
        </defs>
        <rect x={x} y={y} width={size} height={size} rx={r} fill="#FFFFFF" stroke={border ?? "none"} strokeWidth={2} />
        <image
          href={logoDataUrl}
          x={x + 2}
          y={y + 2}
          width={size - 4}
          height={size - 4}
          preserveAspectRatio="xMidYMid meet"
          clipPath={`url(#${clipId})`}
        />
      </g>
    );
  }

  return (
    <g>
      <rect x={x} y={y} width={size} height={size} rx={r} fill={bg} stroke={border ?? "none"} strokeWidth={2} />
      {variant === "cross" && (
        <path
          d={`M${cx - size * 0.11} ${cy - size * 0.28}h${size * 0.22}v${size * 0.17}h${size * 0.17}v${size * 0.22}h-${size * 0.17}v${size * 0.17}h-${size * 0.22}v-${size * 0.17}h-${size * 0.17}v-${size * 0.22}h${size * 0.17}z`}
          fill={fg}
        />
      )}
      {variant === "rx" && (
        <text
          x={cx}
          y={cy + size * 0.16}
          textAnchor="middle"
          fontSize={size * 0.44}
          fontWeight={800}
          fontFamily={FONT_SERIF}
          fill={fg}
        >
          Rx
        </text>
      )}
      {variant === "leaf" && (
        <g transform={`translate(${cx - size * 0.26}, ${cy - size * 0.26}) scale(${(size * 0.52) / 24})`}>
          <path d="M17 8C8 10 5.9 16.17 3.82 21.34L5.71 22l1-2.3A4.49 4.49 0 008 20C19 20 22 3 22 3c-1 2-8 2.25-13 3.25S2 11.5 2 13.5s1.75 3.75 1.75 3.75C7 8 17 8 17 8z" fill={fg} />
        </g>
      )}
      {variant === "heart" && (
        <g transform={`translate(${cx - size * 0.28}, ${cy - size * 0.26}) scale(${(size * 0.56) / 24})`}>
          <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z" fill={fg} />
        </g>
      )}
      {initials && !variant && (
        <text x={cx} y={cy + 8} textAnchor="middle" fontSize={size * 0.38} fontWeight={700} fill={fg}>
          {initials}
        </text>
      )}
    </g>
  );
}

interface Palette {
  bg: string;
  bg2: string;
  accent: string;
  text: string;
  muted: string;
  qrBg: string;
  qrFg: string;
  chipBg: string;
  chipText: string;
  isDark: boolean;
}

function getBackPalette(templateId: CardTemplateId, accentOverride: string): Palette {
  const ov = accentOverride.trim();
  switch (templateId) {
    case "royal-gold":
      return { bg: "#0B0F19", bg2: "#161E31", accent: ov || "#D4AF37", text: "#F8FAFC", muted: "#CBD5E1", qrBg: "#FFFFFF", qrFg: "#0B0F19", chipBg: "rgba(212,175,55,0.14)", chipText: "#FDE68A", isDark: true };
    case "clinical-emerald":
      return { bg: "#064E3B", bg2: "#047857", accent: ov || "#6EE7B7", text: "#FFFFFF", muted: "#D1FAE5", qrBg: "#FFFFFF", qrFg: "#064E3B", chipBg: "rgba(255,255,255,0.14)", chipText: "#FFFFFF", isDark: true };
    case "sapphire-exec":
      return { bg: "#0F172A", bg2: "#1E3A8A", accent: ov || "#38BDF8", text: "#F8FAFC", muted: "#BAE6FD", qrBg: "#FFFFFF", qrFg: "#0F172A", chipBg: "rgba(56,189,248,0.15)", chipText: "#E0F2FE", isDark: true };
    case "rose-ivory":
      return { bg: "#FDFBF7", bg2: "#F6EFEA", accent: ov || "#B76E79", text: "#27272A", muted: "#52525B", qrBg: "#FFFFFF", qrFg: "#27272A", chipBg: "#F3E5E7", chipText: "#88434E", isDark: false };
    case "medtech-minimal":
      return { bg: "#F8FAFC", bg2: "#EFF6FF", accent: ov || "#2563EB", text: "#0F172A", muted: "#475569", qrBg: "#FFFFFF", qrFg: "#0F172A", chipBg: "#DBEAFE", chipText: "#1E40AF", isDark: false };
    case "herbal-heritage":
      return { bg: "#143326", bg2: "#1B4332", accent: ov || "#C89D54", text: "#FAF6EE", muted: "#D8E2DC", qrBg: "#FAF6EE", qrFg: "#143326", chipBg: "rgba(200,157,84,0.16)", chipText: "#F3D9A4", isDark: true };
    case "neon-pulse":
      return { bg: "#111827", bg2: "#1F2937", accent: ov || "#14B8A6", text: "#F9FAFB", muted: "#9CA3AF", qrBg: "#FFFFFF", qrFg: "#111827", chipBg: "rgba(20,184,166,0.16)", chipText: "#5EEAD4", isDark: true };
    case "burgundy-platinum":
      return { bg: "#4C0519", bg2: "#700B26", accent: ov || "#E2E8F0", text: "#FFFFFF", muted: "#FECDD3", qrBg: "#FFFFFF", qrFg: "#4C0519", chipBg: "rgba(255,255,255,0.14)", chipText: "#F8FAFC", isDark: true };
    case "daylight-care":
      return { bg: "#FFFFFF", bg2: "#F0FDFA", accent: ov || "#0D9488", text: "#0F172A", muted: "#475569", qrBg: "#FFFFFF", qrFg: "#0F172A", chipBg: "#CCFBF1", chipText: "#0F766E", isDark: false };
    case "glass-aura":
      return { bg: "#1E1B4B", bg2: "#0F766E", accent: ov || "#2DD4BF", text: "#FFFFFF", muted: "#C7D2FE", qrBg: "#FFFFFF", qrFg: "#1E1B4B", chipBg: "rgba(255,255,255,0.14)", chipText: "#FFFFFF", isDark: true };
  }
}

function CardBackSvg({
  templateId,
  profile,
  idPrefix,
  qrPath,
  qrSize,
  qrLabel,
  className,
  svgRef,
}: {
  templateId: CardTemplateId;
  profile: CardProfile;
  idPrefix: string;
  qrPath: string;
  qrSize: number;
  qrLabel: string;
  className?: string;
  svgRef?: React.Ref<SVGSVGElement>;
}) {
  const pal = getBackPalette(templateId, profile.accentOverride);
  const shop = profile.shopName.trim() || "Your Pharmacy Name";
  const services = profile.services.slice(0, 6);
  const compParts = [
    profile.dlNumber.trim() ? `D.L. No: ${profile.dlNumber.trim()}` : "",
    profile.gstin.trim() ? `GSTIN: ${profile.gstin.trim()}` : "",
  ].filter(Boolean);

  return (
    <svg
      ref={svgRef}
      viewBox="0 0 1050 600"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      role="img"
      aria-label={`${shop} business card back`}
    >
      <defs>
        <linearGradient id={`${idPrefix}-backbg`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor={pal.bg} />
          <stop offset="100%" stopColor={pal.bg2} />
        </linearGradient>
      </defs>
      <rect width="1050" height="600" fill={`url(#${idPrefix}-backbg)`} />

      {/* Subtle architectural frame */}
      <rect
        x={24}
        y={24}
        width={1002}
        height={552}
        rx={16}
        fill="none"
        stroke={pal.accent}
        strokeOpacity={pal.isDark ? 0.35 : 0.25}
        strokeWidth={2}
      />

      {/* Left: Brand & Services */}
      <LogoOrEmblem
        logoDataUrl={profile.logoDataUrl}
        x={60}
        y={56}
        size={64}
        bg={pal.accent}
        fg={pal.isDark ? pal.bg : "#FFFFFF"}
        border={pal.accent}
        clipId={`${idPrefix}-blogo`}
        variant={templateId === "herbal-heritage" ? "leaf" : templateId === "daylight-care" ? "heart" : "rx"}
      />
      <text
        x={142}
        y={84}
        fontSize={fitFontSize(shop, 28, 20, 24)}
        fontWeight={800}
        fontFamily={templateId === "royal-gold" || templateId === "rose-ivory" || templateId === "herbal-heritage" ? FONT_SERIF : FONT_SANS}
        fill={pal.text}
      >
        {shop}
      </text>
      <text x={142} y={110} fontSize={14} fontWeight={500} fontFamily={FONT_SANS} fill={pal.muted}>
        {wrapText(profile.tagline || "Trusted Pharmacy & Wellness Care", 52, 1)[0]}
      </text>

      <line x1={60} y1={146} x2={640} y2={146} stroke={pal.accent} strokeOpacity={0.35} strokeWidth={1.5} />

      <text x={60} y={182} fontSize={13} fontWeight={800} letterSpacing="2" fontFamily={FONT_SANS} fill={pal.accent}>
        PHARMACY SERVICES & FACILITIES
      </text>

      {/* 2-column services */}
      {services.map((srv, idx) => {
        const col = idx % 2;
        const row = Math.floor(idx / 2);
        const bx = 60 + col * 295;
        const by = 204 + row * 68;
        return (
          <g key={srv} transform={`translate(${bx}, ${by})`}>
            <rect width={275} height={50} rx={10} fill={pal.chipBg} stroke={pal.accent} strokeOpacity={0.25} strokeWidth={1} />
            <circle cx={24} cy={25} r={11} fill={pal.accent} />
            <SvgIcon d={ICONS.check} x={15} y={16} size={18} color={pal.isDark ? pal.bg : "#FFFFFF"} />
            <text x={46} y={30} fontSize={15} fontWeight={600} fontFamily={FONT_SANS} fill={pal.text}>
              {srv.length > 24 ? srv.slice(0, 23) + "…" : srv}
            </text>
          </g>
        );
      })}

      {/* Bottom Timings & Compliance */}
      {profile.timings.trim() && (
        <g transform="translate(60, 442)">
          <SvgIcon d={ICONS.clock} x={0} y={-2} size={20} color={pal.accent} />
          <text x={30} y={14} fontSize={16} fontWeight={600} fontFamily={FONT_SANS} fill={pal.text}>
            {wrapText(profile.timings, 54, 1)[0]}
          </text>
        </g>
      )}
      {profile.showCompliance && compParts.length > 0 && (
        <g transform="translate(60, 480)">
          <SvgIcon d={ICONS.shield} x={0} y={-2} size={18} color={pal.accent} />
          <text x={28} y={13} fontSize={13.5} fontWeight={600} fontFamily={FONT_MONO} fill={pal.muted}>
            {compParts.join("  |  ")}
          </text>
        </g>
      )}
      {profile.website.trim() && (
        <g transform="translate(60, 514)">
          <SvgIcon d={ICONS.globe} x={0} y={-2} size={18} color={pal.accent} />
          <text x={28} y={13} fontSize={14} fontWeight={600} fontFamily={FONT_SANS} fill={pal.accent}>
            {profile.website.trim()}
          </text>
        </g>
      )}

      {/* Right: Large Scannable QR Card */}
      <rect
        x={685}
        y={82}
        width={305}
        height={435}
        rx={20}
        fill={pal.isDark ? "rgba(255,255,255,0.06)" : "#FFFFFF"}
        stroke={pal.accent}
        strokeOpacity={0.45}
        strokeWidth={2}
      />
      <QrBlock
        x={722}
        y={114}
        boxSize={230}
        qrPath={qrPath}
        qrModules={qrSize}
        fg={pal.qrFg}
        bg={pal.qrBg}
        border={pal.accent}
      />
      <text x={837} y={386} textAnchor="middle" fontSize={13.5} fontWeight={800} letterSpacing="1.4" fontFamily={FONT_SANS} fill={pal.accent}>
        {qrLabel}
      </text>
      <text x={837} y={412} textAnchor="middle" fontSize={13} fontFamily={FONT_SANS} fill={pal.muted}>
        {profile.qrMode === "whatsapp" ? "Send Prescription Photo" : profile.qrMode === "website" ? "Browse Medicines & Offers" : "1-Tap Phone Contact"}
      </text>
      {(profile.whatsapp || profile.phone) && (
        <g transform="translate(715, 444)">
          <rect width={245} height={42} rx={21} fill={pal.accent} />
          <text x={122.5} y={26} textAnchor="middle" fontSize={15} fontWeight={800} fontFamily={FONT_SANS} fill={pal.isDark ? pal.bg : "#FFFFFF"}>
            {(profile.whatsapp || profile.phone).trim()}
          </text>
        </g>
      )}
    </svg>
  );
}

export default function BusinessCardSvg({
  templateId,
  profile,
  side = "front",
  idPrefix = "card",
  className,
  svgRef,
}: Props) {
  const qrPayload = useMemo(() => buildQrPayload(profile), [profile]);
  const qr = useMemo(() => generateQr(qrPayload.data), [qrPayload.data]);

  if (side === "back") {
    return (
      <CardBackSvg
        templateId={templateId}
        profile={profile}
        idPrefix={idPrefix}
        qrPath={qr.path}
        qrSize={qr.size}
        qrLabel={qrPayload.label}
        className={className}
        svgRef={svgRef}
      />
    );
  }

  const shop = profile.shopName.trim() || "Apex Health Pharmacy";
  const tagline = wrapText(profile.tagline.trim() || "Trusted Care · Genuine Medicines · Fast Delivery", 56, 1)[0];
  const owner = profile.ownerName.trim() || "Pharmacy Owner";
  const desig = profile.designation.trim() || "Proprietor & Reg. Pharmacist";
  const phone = profile.phone.trim() || "+91 98765 43210";
  const whatsapp = profile.whatsapp.trim();
  const email = profile.email.trim();
  const website = profile.website.trim();
  const addrLines = wrapText(profile.address.trim() || "Main Market Road, Near City Hospital", 44, 2);
  const timings = profile.timings.trim();
  const compParts = [
    profile.dlNumber.trim() ? `DL: ${profile.dlNumber.trim()}` : "",
    profile.gstin.trim() ? `GSTIN: ${profile.gstin.trim()}` : "",
  ].filter(Boolean);
  const compText = compParts.join("  •  ");
  const ov = profile.accentOverride.trim();

  // Helper to render contact lines concisely
  const contactRows: { icon: keyof typeof ICONS; text: string }[] = [
    { icon: "phone", text: whatsapp && whatsapp !== phone ? `${phone}  |  WA: ${whatsapp}` : phone },
    ...(whatsapp && whatsapp === phone ? [] : []),
    ...(email ? [{ icon: "mail" as const, text: email }] : []),
    ...(website ? [{ icon: "globe" as const, text: website }] : []),
    ...(addrLines.length ? [{ icon: "pin" as const, text: addrLines[0] }] : []),
  ];

  // =========================================================================
  // 1. ROYAL OBSIDIAN & GOLD
  // =========================================================================
  if (templateId === "royal-gold") {
    const gold = ov || "#D4AF37";
    const goldLight = ov || "#FDE68A";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Royal Gold Card`}>
        <defs>
          <linearGradient id={`${idPrefix}-bg`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#090D16" />
            <stop offset="55%" stopColor="#111827" />
            <stop offset="100%" stopColor="#05070C" />
          </linearGradient>
          <linearGradient id={`${idPrefix}-foil`} x1="0" y1="0" x2="1" y2="0.4">
            <stop offset="0%" stopColor={gold} />
            <stop offset="50%" stopColor={goldLight} />
            <stop offset="100%" stopColor={gold} />
          </linearGradient>
        </defs>
        <rect width="1050" height="600" fill={`url(#${idPrefix}-bg)`} />
        {/* Subtle luxury radial glow */}
        <circle cx="880" cy="120" r="280" fill={gold} fillOpacity="0.06" />
        {/* Double metallic border */}
        <rect x="22" y="22" width="1006" height="556" rx="14" fill="none" stroke={`url(#${idPrefix}-foil)`} strokeWidth="2.2" />
        <rect x="32" y="32" width="986" height="536" rx="10" fill="none" stroke={gold} strokeOpacity="0.28" strokeWidth="1" />

        {/* Corner luxury brackets */}
        <path d="M50 70 V50 H70 M980 50 H1000 V70 M50 530 V550 H70 M980 550 H1000 V530" fill="none" stroke={goldLight} strokeWidth="2.5" />

        {/* Header Logo + Brand */}
        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={64} y={64} size={78} bg="rgba(212,175,55,0.14)" fg={goldLight} border={gold} clipId={`${idPrefix}-lg`} variant="rx" />
        <text x={162} y={98} fontSize={fitFontSize(shop, 36, 24, 21)} fontWeight={700} fontFamily={FONT_SERIF} fill="#FFFFFF" letterSpacing="0.5">
          {shop}
        </text>
        <text x={162} y={130} fontSize={14.5} fontWeight={500} fontFamily={FONT_SANS} fill={goldLight} letterSpacing="0.8">
          {tagline}
        </text>

        {/* Gold Hairline Divider */}
        <line x1={64} y1={174} x2={720} y2={174} stroke={`url(#${idPrefix}-foil)`} strokeWidth={1.6} strokeOpacity={0.75} />

        {/* Owner Identity */}
        <text x={64} y={222} fontSize={26} fontWeight={700} fontFamily={FONT_SANS} fill="#FFFFFF">
          {owner}
        </text>
        <text x={64} y={250} fontSize={14} fontWeight={600} letterSpacing="1.5" fontFamily={FONT_SANS} fill={gold}>
          {desig.toUpperCase()}
        </text>

        {/* Contacts */}
        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(64, ${292 + i * 42})`}>
            <circle cx={12} cy={10} r={13} fill="rgba(212,175,55,0.14)" stroke={gold} strokeOpacity={0.4} strokeWidth={1} />
            <SvgIcon d={ICONS[row.icon]} x={3} y={1} size={18} color={goldLight} />
            <text x={40} y={16} fontSize={17} fontWeight={500} fontFamily={FONT_SANS} fill="#E2E8F0">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={104} y={292 + (contactRows.length - 1) * 42 + 36} fontSize={15} fontFamily={FONT_SANS} fill="#94A3B8">
            {addrLines[1]}
          </text>
        )}

        {/* Footer Timings + Compliance */}
        <line x1={64} y1={506} x2={720} y2={506} stroke={gold} strokeOpacity={0.25} strokeWidth={1} />
        {timings && (
          <text x={64} y={536} fontSize={13.5} fontWeight={600} fontFamily={FONT_SANS} fill={goldLight}>
            {timings}
          </text>
        )}
        {profile.showCompliance && compText && (
          <text x={profile.showQrOnFront ? 720 : 986} y={536} textAnchor="end" fontSize={12.5} fontFamily={FONT_MONO} fill="#94A3B8">
            {compText}
          </text>
        )}

        {/* Right QR Dock */}
        {profile.showQrOnFront ? (
          <g>
            <rect x={764} y={145} width={220} height={295} rx={16} fill="rgba(255,255,255,0.04)" stroke={gold} strokeOpacity={0.45} strokeWidth={1.5} />
            <QrBlock x={789} y={170} boxSize={170} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#0B0F19" bg="#FFFFFF" border={gold} labelColor={goldLight} />
            <text x={874} y={422} textAnchor="middle" fontSize={12} fontFamily={FONT_SANS} fill="#94A3B8">
              Instant Pharmacy Access
            </text>
          </g>
        ) : (
          <g transform="translate(830, 230)">
            <circle cx={60} cy={60} r={56} fill="none" stroke={gold} strokeWidth={1.5} strokeOpacity={0.5} />
            <text x={60} y={76} textAnchor="middle" fontSize={44} fontWeight={700} fontFamily={FONT_SERIF} fill={goldLight}>Rx</text>
          </g>
        )}
      </svg>
    );
  }

  // =========================================================================
  // 2. CLINICAL EMERALD LUXE
  // =========================================================================
  if (templateId === "clinical-emerald") {
    const dark = "#064E3B";
    const accent = ov || "#059669";
    const mint = "#A7F3D0";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Clinical Emerald Card`}>
        <defs>
          <linearGradient id={`${idPrefix}-side`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={dark} />
            <stop offset="100%" stopColor={accent} />
          </linearGradient>
        </defs>
        <rect width="1050" height="600" fill="#FFFFFF" />
        {/* Left Emerald Sidebar */}
        <rect width="340" height="600" fill={`url(#${idPrefix}-side)`} />
        <circle cx="340" cy="540" r="140" fill="#FFFFFF" fillOpacity="0.06" />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={105} y={64} size={130} bg="rgba(255,255,255,0.16)" fg="#FFFFFF" border="rgba(255,255,255,0.4)" clipId={`${idPrefix}-lg`} variant="cross" />

        {timings && (
          <g transform="translate(40, 224)">
            <rect width={260} height={54} rx={10} fill="rgba(0,0,0,0.22)" />
            <text x={130} y={22} textAnchor="middle" fontSize={10.5} fontWeight={700} letterSpacing="1.5" fontFamily={FONT_SANS} fill={mint}>
              STORE TIMINGS
            </text>
            <text x={130} y={42} textAnchor="middle" fontSize={13} fontWeight={600} fontFamily={FONT_SANS} fill="#FFFFFF">
              {wrapText(timings, 30, 1)[0]}
            </text>
          </g>
        )}

        {profile.showQrOnFront && (
          <QrBlock x={85} y={322} boxSize={170} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg={dark} bg="#FFFFFF" labelColor="#FFFFFF" />
        )}

        {/* Right Porcelain Content */}
        <text x={392} y={96} fontSize={12} fontWeight={800} letterSpacing="2.4" fontFamily={FONT_SANS} fill={accent}>
          CERTIFIED PHARMACY & HEALTHCARE
        </text>
        <text x={392} y={144} fontSize={fitFontSize(shop, 38, 24, 19)} fontWeight={800} fontFamily={FONT_SANS} fill="#0F172A">
          {shop}
        </text>
        <text x={392} y={176} fontSize={15} fontWeight={500} fontFamily={FONT_SANS} fill="#64748B">
          {tagline}
        </text>

        <rect x={392} y={204} width={96} height={4} rx={2} fill={accent} />

        <text x={392} y={252} fontSize={24} fontWeight={700} fontFamily={FONT_SANS} fill="#0F172A">
          {owner}
        </text>
        <text x={392} y={278} fontSize={14} fontWeight={600} fontFamily={FONT_SANS} fill={accent}>
          {desig}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(392, ${318 + i * 44})`}>
            <rect width={30} height={30} rx={8} fill="#ECFDF5" />
            <SvgIcon d={ICONS[row.icon]} x={6} y={6} size={18} color={accent} />
            <text x={44} y={21} fontSize={17} fontWeight={500} fontFamily={FONT_SANS} fill="#1E293B">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={436} y={318 + (contactRows.length - 1) * 44 + 40} fontSize={15} fontFamily={FONT_SANS} fill="#64748B">
            {addrLines[1]}
          </text>
        )}

        {/* Bottom Compliance Bar */}
        {profile.showCompliance && compText && (
          <g transform="translate(392, 536)">
            <rect width={604} height={34} rx={8} fill="#F8FAFC" stroke="#E2E8F0" strokeWidth={1} />
            <text x={16} y={22} fontSize={12.5} fontWeight={600} fontFamily={FONT_MONO} fill="#475569">
              {compText}
            </text>
          </g>
        )}
      </svg>
    );
  }

  // =========================================================================
  // 3. MIDNIGHT SAPPHIRE EXECUTIVE
  // =========================================================================
  if (templateId === "sapphire-exec") {
    const cyan = ov || "#38BDF8";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Sapphire Executive Card`}>
        <defs>
          <linearGradient id={`${idPrefix}-bg`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#090E1A" />
            <stop offset="55%" stopColor="#0F172A" />
            <stop offset="100%" stopColor="#1E3A8A" />
          </linearGradient>
        </defs>
        <rect width="1050" height="600" fill={`url(#${idPrefix}-bg)`} />
        {/* Architectural Prism Shards */}
        <polygon points="730,0 1050,0 1050,600 580,600" fill="#1E40AF" fillOpacity="0.25" />
        <polygon points="840,0 1050,0 1050,380" fill={cyan} fillOpacity="0.12" />
        <line x1="730" y1="0" x2="580" y2="600" stroke={cyan} strokeOpacity="0.35" strokeWidth="2" />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={60} y={56} size={74} bg="rgba(56,189,248,0.16)" fg={cyan} border={cyan} clipId={`${idPrefix}-lg`} variant="cross" />
        <text x={152} y={88} fontSize={fitFontSize(shop, 34, 22, 22)} fontWeight={800} fontFamily={FONT_SANS} fill="#FFFFFF">
          {shop}
        </text>
        <text x={152} y={118} fontSize={14.5} fontWeight={500} fontFamily={FONT_SANS} fill="#BAE6FD">
          {tagline}
        </text>

        {/* Owner Block */}
        <rect x={60} y={168} width={5} height={54} rx={2.5} fill={cyan} />
        <text x={80} y={193} fontSize={26} fontWeight={700} fontFamily={FONT_SANS} fill="#FFFFFF">
          {owner}
        </text>
        <text x={80} y={220} fontSize={14} fontWeight={600} letterSpacing="1.2" fontFamily={FONT_SANS} fill={cyan}>
          {desig.toUpperCase()}
        </text>

        {/* Contact list */}
        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(60, ${268 + i * 44})`}>
            <SvgIcon d={ICONS[row.icon]} x={0} y={2} size={20} color={cyan} />
            <text x={34} y={18} fontSize={17} fontWeight={500} fontFamily={FONT_SANS} fill="#E2E8F0">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={94} y={268 + (contactRows.length - 1) * 44 + 38} fontSize={15} fontFamily={FONT_SANS} fill="#94A3B8">
            {addrLines[1]}
          </text>
        )}

        {/* Bottom strip */}
        {timings && (
          <g transform="translate(60, 520)">
            <rect width={350} height={34} rx={17} fill="rgba(56,189,248,0.14)" stroke={cyan} strokeOpacity={0.35} strokeWidth={1} />
            <text x={18} y={22} fontSize={13} fontWeight={600} fontFamily={FONT_SANS} fill="#E0F2FE">
              {wrapText(timings, 38, 1)[0]}
            </text>
          </g>
        )}
        {profile.showCompliance && compText && (
          <text x={60} y={498} fontSize={12.5} fontFamily={FONT_MONO} fill="#93C5FD">
            {compText}
          </text>
        )}

        {/* Right QR Card */}
        {profile.showQrOnFront && (
          <g>
            <rect x={755} y={145} width={235} height={305} rx={20} fill="rgba(15,23,42,0.78)" stroke={cyan} strokeOpacity={0.55} strokeWidth={2} />
            <QrBlock x={787} y={172} boxSize={170} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#0F172A" bg="#FFFFFF" labelColor={cyan} />
            <text x={872} y={428} textAnchor="middle" fontSize={12} fontWeight={600} fontFamily={FONT_SANS} fill="#CBD5E1">
              Fast Delivery · Genuine Rx
            </text>
          </g>
        )}
      </svg>
    );
  }

  // =========================================================================
  // 4. PEARL IVORY & ROSE GOLD
  // =========================================================================
  if (templateId === "rose-ivory") {
    const rose = ov || "#B76E79";
    const roseDark = "#88434E";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Pearl Rose Gold Card`}>
        <rect width="1050" height="600" fill="#FDFBF7" />
        {/* Soft curved wellness arc */}
        <path d="M0 0 H1050 V165 Q525 225 0 165 Z" fill="#F6ECEE" />
        <rect x="28" y="28" width="994" height="544" rx="18" fill="none" stroke={rose} strokeOpacity="0.4" strokeWidth="1.8" />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={68} y={54} size={82} bg="#FFFFFF" fg={roseDark} border={rose} clipId={`${idPrefix}-lg`} variant="leaf" />
        <text x={170} y={90} fontSize={fitFontSize(shop, 36, 24, 22)} fontWeight={700} fontFamily={FONT_SERIF} fill="#27272A">
          {shop}
        </text>
        <text x={170} y={122} fontSize={15} fontWeight={500} fontFamily={FONT_SANS} fill={roseDark}>
          {tagline}
        </text>

        <text x={68} y={248} fontSize={26} fontWeight={700} fontFamily={FONT_SERIF} fill="#18181B">
          {owner}
        </text>
        <text x={68} y={276} fontSize={14} fontWeight={700} letterSpacing="1.6" fontFamily={FONT_SANS} fill={rose}>
          {desig.toUpperCase()}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(68, ${314 + i * 42})`}>
            <circle cx={13} cy={12} r={13} fill="#F6ECEE" />
            <SvgIcon d={ICONS[row.icon]} x={4} y={3} size={18} color={roseDark} />
            <text x={40} y={18} fontSize={16.5} fontWeight={500} fontFamily={FONT_SANS} fill="#3F3F46">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={108} y={314 + (contactRows.length - 1) * 42 + 36} fontSize={14.5} fontFamily={FONT_SANS} fill="#71717A">
            {addrLines[1]}
          </text>
        )}

        {timings && (
          <text x={68} y={536} fontSize={13.5} fontWeight={600} fontFamily={FONT_SANS} fill={roseDark}>
            {timings}
          </text>
        )}
        {profile.showCompliance && compText && (
          <text x={980} y={536} textAnchor="end" fontSize={12.5} fontFamily={FONT_MONO} fill="#71717A">
            {compText}
          </text>
        )}

        {profile.showQrOnFront && (
          <QrBlock x={785} y={230} boxSize={180} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#27272A" bg="#FFFFFF" border={rose} labelColor={roseDark} />
        )}
      </svg>
    );
  }

  // =========================================================================
  // 5. MEDTECH SWISS MINIMALIST
  // =========================================================================
  if (templateId === "medtech-minimal") {
    const blue = ov || "#2563EB";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} MedTech Minimalist Card`}>
        <rect width="1050" height="600" fill="#FFFFFF" />
        {/* Left Swiss Accent Bar */}
        <rect x="0" y="0" width="22" height="600" fill={blue} />
        {/* Subtle top-right dot matrix */}
        <rect x="64" y="48" width="922" height="1" fill="#E2E8F0" />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={64} y={76} size={72} bg={blue} fg="#FFFFFF" clipId={`${idPrefix}-lg`} variant="cross" />
        <text x={156} y={108} fontSize={fitFontSize(shop, 36, 24, 22)} fontWeight={800} fontFamily={FONT_SANS} fill="#0F172A">
          {shop}
        </text>
        <text x={156} y={138} fontSize={15} fontWeight={500} fontFamily={FONT_SANS} fill="#64748B">
          {tagline}
        </text>

        <rect x="64" y="182" width="660" height="1.5" fill="#E2E8F0" />

        <text x={64} y={232} fontSize={27} fontWeight={800} fontFamily={FONT_SANS} fill="#0F172A">
          {owner}
        </text>
        <text x={64} y={260} fontSize={14} fontWeight={700} letterSpacing="1" fontFamily={FONT_SANS} fill={blue}>
          {desig}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(64, ${300 + i * 43})`}>
            <SvgIcon d={ICONS[row.icon]} x={0} y={2} size={19} color={blue} />
            <text x={32} y={18} fontSize={17} fontWeight={600} fontFamily={FONT_SANS} fill="#1E293B">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={96} y={300 + (contactRows.length - 1) * 43 + 38} fontSize={15} fontFamily={FONT_SANS} fill="#64748B">
            {addrLines[1]}
          </text>
        )}

        {/* Bottom light bar */}
        <rect x="22" y="512" width="1028" height="88" fill="#F8FAFC" />
        <line x1="22" y1="512" x2="1050" y2="512" stroke="#E2E8F0" strokeWidth="1" />
        {timings && (
          <g transform="translate(64, 544)">
            <SvgIcon d={ICONS.clock} x={0} y={-1} size={18} color={blue} />
            <text x={28} y={14} fontSize={14.5} fontWeight={600} fontFamily={FONT_SANS} fill="#0F172A">
              {timings}
            </text>
          </g>
        )}
        {profile.showCompliance && compText && (
          <text x={986} y={558} textAnchor="end" fontSize={13} fontWeight={600} fontFamily={FONT_MONO} fill="#475569">
            {compText}
          </text>
        )}

        {profile.showQrOnFront && (
          <g>
            <rect x={768} y={178} width={220} height={272} rx={16} fill="#F8FAFC" stroke="#CBD5E1" strokeWidth={1.5} />
            <QrBlock x={793} y={198} boxSize={170} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#0F172A" bg="#FFFFFF" labelColor={blue} />
            <text x={878} y={428} textAnchor="middle" fontSize={11.5} fontWeight={600} fontFamily={FONT_SANS} fill="#64748B">
              100% Genuine Medicines
            </text>
          </g>
        )}
      </svg>
    );
  }

  // =========================================================================
  // 6. AYURVEDIC & HERBAL HERITAGE
  // =========================================================================
  if (templateId === "herbal-heritage") {
    const forest = "#143326";
    const brass = ov || "#C89D54";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Herbal Heritage Card`}>
        <rect width="1050" height="600" fill="#FAF6EE" />
        {/* Right Forest Panel */}
        <polygon points="690,0 1050,0 1050,600 610,600" fill={forest} />
        <line x1="690" y1="0" x2="610" y2="600" stroke={brass} strokeWidth="5" />
        <rect x="24" y="24" width="1002" height="552" rx="12" fill="none" stroke={brass} strokeOpacity="0.45" strokeWidth="1.5" />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={60} y={56} size={76} bg={forest} fg={brass} border={brass} clipId={`${idPrefix}-lg`} variant="leaf" />
        <text x={152} y={88} fontSize={fitFontSize(shop, 34, 22, 19)} fontWeight={700} fontFamily={FONT_SERIF} fill={forest}>
          {shop}
        </text>
        <text x={152} y={118} fontSize={14} fontWeight={600} fontFamily={FONT_SANS} fill="#7C5E2A">
          {wrapText(tagline, 42, 1)[0]}
        </text>

        <line x1={60} y1={158} x2={590} y2={158} stroke={brass} strokeWidth={1.5} strokeOpacity={0.6} />

        <text x={60} y={206} fontSize={26} fontWeight={700} fontFamily={FONT_SERIF} fill={forest}>
          {owner}
        </text>
        <text x={60} y={234} fontSize={13.5} fontWeight={700} letterSpacing="1.3" fontFamily={FONT_SANS} fill="#8C672A">
          {desig.toUpperCase()}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(60, ${274 + i * 44})`}>
            <circle cx={13} cy={12} r={13} fill={forest} />
            <SvgIcon d={ICONS[row.icon]} x={4} y={3} size={18} color={brass} />
            <text x={38} y={18} fontSize={16} fontWeight={600} fontFamily={FONT_SANS} fill="#1F2937">
              {wrapText(row.text, 40, 1)[0]}
            </text>
          </g>
        ))}

        {timings && (
          <text x={60} y={510} fontSize={13.5} fontWeight={700} fontFamily={FONT_SANS} fill={forest}>
            {timings}
          </text>
        )}
        {profile.showCompliance && compText && (
          <text x={60} y={542} fontSize={12.5} fontFamily={FONT_MONO} fill="#57534E">
            {compText}
          </text>
        )}

        {/* Right Forest Panel Content */}
        {profile.showQrOnFront ? (
          <g>
            <text x={850} y={110} textAnchor="middle" fontSize={13} fontWeight={800} letterSpacing="2" fontFamily={FONT_SANS} fill={brass}>
              AUTHENTIC CARE
            </text>
            <QrBlock x={755} y={142} boxSize={190} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg={forest} bg="#FAF6EE" border={brass} labelColor="#FAF6EE" />
            <text x={850} y={406} textAnchor="middle" fontSize={13} fontFamily={FONT_SANS} fill="#D8E2DC">
              Allopathic · Herbal · Wellness
            </text>
          </g>
        ) : (
          <text x={850} y={315} textAnchor="middle" fontSize={54} fontFamily={FONT_SERIF} fontWeight={700} fill={brass}>
            Rx
          </text>
        )}
      </svg>
    );
  }

  // =========================================================================
  // 7. EXPRESS 24x7 NEON PULSE
  // =========================================================================
  if (templateId === "neon-pulse") {
    const teal = ov || "#14B8A6";
    const glow = "#5EEAD4";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Express 24x7 Card`}>
        <rect width="1050" height="600" fill="#111827" />
        {/* ECG Pulse Waveform across upper-middle */}
        <path
          d="M0 175 H520 L542 135 L566 215 L590 115 L614 205 L632 175 H1050"
          fill="none"
          stroke={teal}
          strokeOpacity="0.32"
          strokeWidth="3"
        />
        <rect x="0" y="0" width="1050" height="8" fill={teal} />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={60} y={50} size={74} bg="rgba(20,184,166,0.16)" fg={glow} border={teal} clipId={`${idPrefix}-lg`} variant="cross" />
        <text x={152} y={84} fontSize={fitFontSize(shop, 36, 23, 21)} fontWeight={800} fontFamily={FONT_SANS} fill="#FFFFFF">
          {shop}
        </text>
        <text x={152} y={114} fontSize={14.5} fontWeight={500} fontFamily={FONT_SANS} fill="#9CA3AF">
          {tagline}
        </text>

        {/* Status Pill */}
        <g transform="translate(778, 56)">
          <rect width={210} height={38} rx={19} fill="rgba(20,184,166,0.18)" stroke={teal} strokeWidth={1.5} />
          <circle cx={22} cy={19} r={5} fill={glow} />
          <text x={36} y={24} fontSize={12.5} fontWeight={800} letterSpacing="1" fontFamily={FONT_SANS} fill={glow}>
            EXPRESS PHARMACY
          </text>
        </g>

        <text x={60} y={232} fontSize={26} fontWeight={700} fontFamily={FONT_SANS} fill="#FFFFFF">
          {owner}
        </text>
        <text x={60} y={260} fontSize={14} fontWeight={700} letterSpacing="1.4" fontFamily={FONT_SANS} fill={teal}>
          {desig.toUpperCase()}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(60, ${298 + i * 42})`}>
            <SvgIcon d={ICONS[row.icon]} x={0} y={2} size={19} color={glow} />
            <text x={34} y={18} fontSize={17} fontWeight={500} fontFamily={FONT_SANS} fill="#E5E7EB">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={94} y={298 + (contactRows.length - 1) * 42 + 36} fontSize={15} fontFamily={FONT_SANS} fill="#9CA3AF">
            {addrLines[1]}
          </text>
        )}

        {timings && (
          <g transform="translate(60, 520)">
            <SvgIcon d={ICONS.clock} x={0} y={0} size={18} color={glow} />
            <text x={28} y={15} fontSize={14} fontWeight={700} fontFamily={FONT_SANS} fill={glow}>
              {timings}
            </text>
          </g>
        )}
        {profile.showCompliance && compText && (
          <text x={60} y={495} fontSize={12.5} fontFamily={FONT_MONO} fill="#9CA3AF">
            {compText}
          </text>
        )}

        {profile.showQrOnFront && (
          <QrBlock x={790} y={232} boxSize={185} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#111827" bg="#FFFFFF" border={teal} labelColor={glow} />
        )}
      </svg>
    );
  }

  // =========================================================================
  // 8. CORPORATE BURGUNDY & PLATINUM B2B
  // =========================================================================
  if (templateId === "burgundy-platinum") {
    const plat = ov || "#E2E8F0";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Burgundy Platinum Card`}>
        <defs>
          <linearGradient id={`${idPrefix}-bg`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#4C0519" />
            <stop offset="100%" stopColor="#881337" />
          </linearGradient>
        </defs>
        <rect width="1050" height="600" fill={`url(#${idPrefix}-bg)`} />
        {/* Platinum left band */}
        <rect x="0" y="0" width="90" height="600" fill="#F1F5F9" />
        <rect x="90" y="0" width="6" height="600" fill="#CBD5E1" />
        <text x="45" y="300" textAnchor="middle" transform="rotate(-90 45 300)" fontSize={15} fontWeight={800} letterSpacing="5" fontFamily={FONT_SANS} fill="#4C0519">
          LICENSED PHARMACY
        </text>

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={140} y={56} size={78} bg="rgba(255,255,255,0.12)" fg="#FFFFFF" border={plat} clipId={`${idPrefix}-lg`} variant="rx" />
        <text x={238} y={90} fontSize={fitFontSize(shop, 36, 23, 20)} fontWeight={700} fontFamily={FONT_SERIF} fill="#FFFFFF">
          {shop}
        </text>
        <text x={238} y={120} fontSize={14.5} fontWeight={500} fontFamily={FONT_SANS} fill="#FECDD3">
          {tagline}
        </text>

        <line x1={140} y1={164} x2={720} y2={164} stroke={plat} strokeOpacity={0.35} strokeWidth={1.5} />

        <text x={140} y={214} fontSize={26} fontWeight={700} fontFamily={FONT_SANS} fill="#FFFFFF">
          {owner}
        </text>
        <text x={140} y={242} fontSize={14} fontWeight={600} letterSpacing="1.3" fontFamily={FONT_SANS} fill={plat}>
          {desig.toUpperCase()}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(140, ${282 + i * 42})`}>
            <SvgIcon d={ICONS[row.icon]} x={0} y={2} size={18} color="#FDA4AF" />
            <text x={32} y={17} fontSize={16.5} fontWeight={500} fontFamily={FONT_SANS} fill="#F8FAFC">
              {wrapText(row.text, 44, 1)[0]}
            </text>
          </g>
        ))}

        {timings && (
          <text x={140} y={504} fontSize={13.5} fontWeight={600} fontFamily={FONT_SANS} fill="#FECDD3">
            {timings}
          </text>
        )}
        {profile.showCompliance && compText && (
          <text x={140} y={538} fontSize={13} fontWeight={700} fontFamily={FONT_MONO} fill={plat}>
            {compText}
          </text>
        )}

        {profile.showQrOnFront && (
          <QrBlock x={786} y={190} boxSize={190} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#4C0519" bg="#FFFFFF" border={plat} labelColor="#FFFFFF" />
        )}
      </svg>
    );
  }

  // =========================================================================
  // 9. DAYLIGHT CORAL & TEAL CARE
  // =========================================================================
  if (templateId === "daylight-care") {
    const teal = ov || "#0D9488";
    const coral = "#F43F5E";
    return (
      <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Daylight Care Card`}>
        <rect width="1050" height="600" fill="#FFFFFF" />
        {/* Teal Wave Header */}
        <path d="M0 0 H1050 V168 Q750 220 480 176 Q220 132 0 180 Z" fill={teal} />

        <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={64} y={40} size={86} bg="#FFFFFF" fg={coral} border="#CCFBF1" clipId={`${idPrefix}-lg`} variant="heart" />
        <text x={172} y={78} fontSize={fitFontSize(shop, 36, 23, 21)} fontWeight={800} fontFamily={FONT_SANS} fill="#FFFFFF">
          {shop}
        </text>
        <text x={172} y={110} fontSize={15} fontWeight={500} fontFamily={FONT_SANS} fill="#CCFBF1">
          {tagline}
        </text>

        <text x={64} y={248} fontSize={26} fontWeight={800} fontFamily={FONT_SANS} fill="#0F172A">
          {owner}
        </text>
        <text x={64} y={276} fontSize={14} fontWeight={700} fontFamily={FONT_SANS} fill={teal}>
          {desig}
        </text>

        {contactRows.slice(0, 4).map((row, i) => (
          <g key={i} transform={`translate(64, ${314 + i * 42})`}>
            <circle cx={13} cy={12} r={13} fill="#F0FDFA" />
            <SvgIcon d={ICONS[row.icon]} x={4} y={3} size={18} color={teal} />
            <text x={40} y={18} fontSize={16.5} fontWeight={600} fontFamily={FONT_SANS} fill="#1E293B">
              {row.text}
            </text>
          </g>
        ))}
        {addrLines[1] && (
          <text x={104} y={314 + (contactRows.length - 1) * 42 + 36} fontSize={14.5} fontFamily={FONT_SANS} fill="#64748B">
            {addrLines[1]}
          </text>
        )}

        {/* Bottom coral-accented bar */}
        <rect x="64" y="514" width="660" height="44" rx="10" fill="#F8FAFC" stroke="#E2E8F0" strokeWidth={1} />
        <rect x="64" y="514" width="8" height="44" rx="4" fill={coral} />
        {timings && (
          <text x={88} y={541} fontSize={13.5} fontWeight={700} fontFamily={FONT_SANS} fill="#0F172A">
            {wrapText(timings, 46, 1)[0]}
          </text>
        )}
        {profile.showCompliance && compText && (
          <text x={710} y={541} textAnchor="end" fontSize={12} fontFamily={FONT_MONO} fill="#475569">
            {compText}
          </text>
        )}

        {profile.showQrOnFront && (
          <g>
            <rect x={768} y={214} width={220} height={272} rx={18} fill="#F0FDFA" stroke={teal} strokeOpacity={0.35} strokeWidth={2} />
            <QrBlock x={793} y={234} boxSize={170} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#0F172A" bg="#FFFFFF" labelColor={teal} />
            <text x={878} y={466} textAnchor="middle" fontSize={12} fontWeight={700} fontFamily={FONT_SANS} fill={coral}>
              Quick Home Delivery
            </text>
          </g>
        )}
      </svg>
    );
  }

  // =========================================================================
  // 10. GLASSMORPHIC GRADIENT AURA
  // =========================================================================
  const auraAccent = ov || "#2DD4BF";
  return (
    <svg ref={svgRef} viewBox="0 0 1050 600" xmlns="http://www.w3.org/2000/svg" className={className} role="img" aria-label={`${shop} Glassmorphic Aura Card`}>
      <defs>
        <linearGradient id={`${idPrefix}-bg`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#1E1B4B" />
          <stop offset="50%" stopColor="#3730A3" />
          <stop offset="100%" stopColor="#0F766E" />
        </linearGradient>
      </defs>
      <rect width="1050" height="600" fill={`url(#${idPrefix}-bg)`} />
      {/* Aurora Blobs */}
      <circle cx="170" cy="120" r="210" fill="#818CF8" fillOpacity="0.28" />
      <circle cx="900" cy="490" r="240" fill={auraAccent} fillOpacity="0.24" />
      <circle cx="620" cy="80" r="140" fill="#F472B6" fillOpacity="0.16" />

      {/* Main Frosted Glass Container */}
      <rect
        x="36"
        y="36"
        width="978"
        height="528"
        rx="24"
        fill="rgba(255,255,255,0.11)"
        stroke="rgba(255,255,255,0.32)"
        strokeWidth="1.8"
      />

      <LogoOrEmblem logoDataUrl={profile.logoDataUrl} x={72} y={70} size={76} bg="rgba(255,255,255,0.18)" fg="#FFFFFF" border="rgba(255,255,255,0.45)" clipId={`${idPrefix}-lg`} variant="cross" />
      <text x={166} y={102} fontSize={fitFontSize(shop, 35, 22, 21)} fontWeight={800} fontFamily={FONT_SANS} fill="#FFFFFF">
        {shop}
      </text>
      <text x={166} y={132} fontSize={14.5} fontWeight={500} fontFamily={FONT_SANS} fill="#E0E7FF">
        {tagline}
      </text>

      <line x1={72} y1={174} x2={710} y2={174} stroke="rgba(255,255,255,0.22)" strokeWidth={1.5} />

      <text x={72} y={222} fontSize={26} fontWeight={700} fontFamily={FONT_SANS} fill="#FFFFFF">
        {owner}
      </text>
      <text x={72} y={250} fontSize={14} fontWeight={700} letterSpacing="1.3" fontFamily={FONT_SANS} fill={auraAccent}>
        {desig.toUpperCase()}
      </text>

      {contactRows.slice(0, 4).map((row, i) => (
        <g key={i} transform={`translate(72, ${290 + i * 42})`}>
          <rect width={28} height={28} rx={8} fill="rgba(255,255,255,0.14)" />
          <SvgIcon d={ICONS[row.icon]} x={5} y={5} size={18} color={auraAccent} />
          <text x={42} y={19} fontSize={16.5} fontWeight={500} fontFamily={FONT_SANS} fill="#F8FAFC">
            {row.text}
          </text>
        </g>
      ))}
      {addrLines[1] && (
        <text x={114} y={290 + (contactRows.length - 1) * 42 + 36} fontSize={14.5} fontFamily={FONT_SANS} fill="#C7D2FE">
          {addrLines[1]}
        </text>
      )}

      {timings && (
        <text x={72} y={512} fontSize={13.5} fontWeight={600} fontFamily={FONT_SANS} fill="#CCFBF1">
          {timings}
        </text>
      )}
      {profile.showCompliance && compText && (
        <text x={72} y={540} fontSize={12} fontFamily={FONT_MONO} fill="#C7D2FE">
          {compText}
        </text>
      )}

      {profile.showQrOnFront && (
        <g>
          <rect x={755} y={146} width={222} height={310} rx={20} fill="rgba(255,255,255,0.14)" stroke="rgba(255,255,255,0.35)" strokeWidth={1.5} />
          <QrBlock x={781} y={172} boxSize={170} qrPath={qr.path} qrModules={qr.size} label={qrPayload.label} fg="#1E1B4B" bg="#FFFFFF" labelColor="#FFFFFF" />
          <text x={866} y={432} textAnchor="middle" fontSize={12} fontWeight={600} fontFamily={FONT_SANS} fill="#E0E7FF">
            Digital Pharmacy Card
          </text>
        </g>
      )}
    </svg>
  );
}
