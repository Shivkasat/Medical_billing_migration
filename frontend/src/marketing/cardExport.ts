import { waPhone } from "../lib/format";
import { buildVCard, type CardProfile } from "./types";

function serializeSvg(svgEl: SVGSVGElement, width: number, height: number): string {
  const clone = svgEl.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");
  clone.setAttribute("width", String(width));
  clone.setAttribute("height", String(height));
  return new XMLSerializer().serializeToString(clone);
}

export function svgElementToPngBlob(svgEl: SVGSVGElement, width = 2100, height = 1200): Promise<Blob> {
  return new Promise((resolve, reject) => {
    const svgText = serializeSvg(svgEl, width, height);
    const svgBlob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d");
      if (!ctx) return reject(new Error("Could not initialize canvas."));
      ctx.drawImage(img, 0, 0, width, height);
      canvas.toBlob(
        (blob) => (blob ? resolve(blob) : reject(new Error("PNG export failed."))),
        "image/png",
        1.0,
      );
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Could not render card image."));
    };
    img.src = url;
  });
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadSvg(svgEl: SVGSVGElement, filename: string): void {
  const svgText = serializeSvg(svgEl, 1050, 600);
  downloadBlob(new Blob([svgText], { type: "image/svg+xml;charset=utf-8" }), filename);
}

export function safeSlug(name: string): string {
  return (name || "pharmacy-card")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "") || "pharmacy-card";
}

export function downloadVCard(profile: CardProfile): void {
  const vcf = buildVCard(profile);
  downloadBlob(new Blob([vcf], { type: "text/vcard;charset=utf-8" }), `${safeSlug(profile.shopName)}.vcf`);
}

export function formatShareText(profile: CardProfile): string {
  const lines = [
    `*${profile.shopName || "Our Pharmacy"}*`,
    profile.tagline ? `_${profile.tagline}_` : "",
    "",
    profile.ownerName ? `👤 ${profile.ownerName}${profile.designation ? ` (${profile.designation})` : ""}` : "",
    profile.phone ? `📞 Call: ${profile.phone}` : "",
    profile.whatsapp ? `💬 WhatsApp Rx: ${profile.whatsapp}` : "",
    profile.timings ? `🕒 Timings: ${profile.timings}` : "",
    profile.address ? `📍 Address: ${profile.address}` : "",
    profile.website ? `🌐 Order Online: ${profile.website}` : "",
    profile.dlNumber ? `🛡️ D.L. No: ${profile.dlNumber}` : "",
    profile.services.length ? `\n✅ ${profile.services.slice(0, 6).join(" · ")}` : "",
    waPhone(profile.whatsapp || profile.phone)
      ? `\n📲 Send prescription on WhatsApp: https://wa.me/${waPhone(profile.whatsapp || profile.phone)}`
      : "",
  ].filter((x) => x !== "");
  return lines.join("\n");
}

export function shareOnWhatsApp(profile: CardProfile): void {
  const text = formatShareText(profile);
  window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, "_blank", "noopener,noreferrer");
}

export async function shareCardImage(
  svgEl: SVGSVGElement,
  profile: CardProfile,
  side: "front" | "back",
): Promise<"shared" | "downloaded"> {
  const blob = await svgElementToPngBlob(svgEl);
  const filename = `${safeSlug(profile.shopName)}-card-${side}.png`;
  const file = new File([blob], filename, { type: "image/png" });
  const nav = navigator as Navigator & { canShare?: (data?: ShareData) => boolean };
  if (typeof nav.share === "function" && (!nav.canShare || nav.canShare({ files: [file] }))) {
    try {
      await nav.share({
        title: `${profile.shopName} — Business Card`,
        text: formatShareText(profile),
        files: [file],
      });
      return "shared";
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        throw err;
      }
      // Fall through to PNG download if share fails on desktop
    }
  }
  downloadBlob(blob, filename);
  return "downloaded";
}

export function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!/^image\/(png|jpeg|webp|svg\+xml)$/.test(file.type)) {
      return reject(new Error("Choose a PNG, JPEG, WebP or SVG logo."));
    }
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Could not read logo file."));
    reader.readAsDataURL(file);
  });
}

/** Fetches a same-origin logo URL and converts it to a data URL so SVG->PNG canvas export never taints. */
export async function urlToDataUrl(url: string): Promise<string | null> {
  try {
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) return null;
    const blob = await res.blob();
    return await new Promise<string | null>((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result));
      r.onerror = () => resolve(null);
      r.readAsDataURL(blob);
    });
  } catch {
    return null;
  }
}
