import { useCallback, useEffect, useRef, useState } from "react";
import { BrowserMultiFormatReader } from "@zxing/browser";
import { BarcodeFormat, DecodeHintType } from "@zxing/library";
import { ScanDebouncer } from "../lib/barcodeIntel";

export interface DetectedBarcode {
  rawValue: string;
  format: string;
}

interface BarcodeCameraScannerProps {
  onDetect: (barcode: DetectedBarcode) => void;
  continuous?: boolean;
  debounceMs?: number;
  paused?: boolean;
  compact?: boolean;
  onCameraError?: (msg: string) => void;
}

interface NativeBarcodeDetector {
  detect: (source: ImageBitmapSource) => Promise<Array<{ rawValue: string; format: string }>>;
}

interface ExtendedTrackCapabilities extends MediaTrackCapabilities {
  torch?: boolean;
  focusMode?: string[];
  zoom?: { min: number; max: number; step: number };
}

const NATIVE_FORMATS = [
  "qr_code",
  "ean_13",
  "ean_8",
  "upc_a",
  "upc_e",
  "code_128",
  "code_39",
  "data_matrix",
];

function isValidGtinCheckDigit(code: string): boolean {
  if (!/^\d+$/.test(code)) return true;
  if (![8, 12, 13, 14].includes(code.length)) return true;
  const digits = code.split("").map(Number);
  const check = digits.pop()!;
  let sum = 0;
  const rev = digits.reverse();
  for (let i = 0; i < rev.length; i++) {
    sum += rev[i] * (i % 2 === 0 ? 3 : 1);
  }
  return (10 - (sum % 10)) % 10 === check;
}

function createZxingReader(): BrowserMultiFormatReader {
  const hints = new Map();
  hints.set(DecodeHintType.POSSIBLE_FORMATS, [
    BarcodeFormat.QR_CODE,
    BarcodeFormat.EAN_13,
    BarcodeFormat.EAN_8,
    BarcodeFormat.UPC_A,
    BarcodeFormat.UPC_E,
    BarcodeFormat.CODE_128,
    BarcodeFormat.CODE_39,
    BarcodeFormat.DATA_MATRIX,
  ]);
  hints.set(DecodeHintType.TRY_HARDER, true);
  return new BrowserMultiFormatReader(hints, { delayBetweenScanAttempts: 100 });
}

export default function BarcodeCameraScanner({
  onDetect,
  continuous = true,
  debounceMs = 1500,
  paused = false,
  compact = false,
  onCameraError,
}: BarcodeCameraScannerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const zxingControlsRef = useRef<{ stop: () => void } | null>(null);
  const rafRef = useRef<number | null>(null);
  const debouncerRef = useRef(new ScanDebouncer(debounceMs));
  const consensusRef = useRef<{ code: string; count: number; ts: number }>({ code: "", count: 0, ts: 0 });
  const onDetectRef = useRef(onDetect);
  onDetectRef.current = onDetect;

  const [facingMode, setFacingMode] = useState<"environment" | "user">("environment");
  const [torchOn, setTorchOn] = useState(false);
  const [torchSupported, setTorchSupported] = useState(false);
  const [zoomRange, setZoomRange] = useState<{ min: number; max: number; step: number } | null>(null);
  const [zoomVal, setZoomVal] = useState<number>(1);
  const [focusSupported, setFocusSupported] = useState(false);
  const [cameraState, setCameraState] = useState<"starting" | "active" | "paused" | "error">("starting");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [engineLabel, setEngineLabel] = useState<string>("Initializing…");
  const [manualCode, setManualCode] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    debouncerRef.current.setDebounceMs(debounceMs);
  }, [debounceMs]);

  const stopCamera = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (zxingControlsRef.current) {
      try {
        zxingControlsRef.current.stop();
      } catch {
        // ignore
      }
      zxingControlsRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setTorchOn(false);
    setTorchSupported(false);
    setZoomRange(null);
    setFocusSupported(false);
  }, []);

  const handleDecoded = useCallback(
    (rawValue: string, format: string) => {
      if (paused) return;
      const clean = (rawValue || "").trim();
      if (!clean) return;
      const fmt = (format || "UNKNOWN").toUpperCase();

      // Reject 1D GTIN reads that fail check-digit validation
      if (["EAN_13", "EAN_8", "UPC_A"].includes(fmt) && !isValidGtinCheckDigit(clean)) {
        return;
      }

      // 2-frame consensus for 1D barcodes to eliminate blurry single-frame misreads
      const is2D = fmt.includes("QR") || fmt.includes("DATA_MATRIX");
      if (!is2D) {
        const now = Date.now();
        const prev = consensusRef.current;
        if (prev.code === clean && now - prev.ts <= 700) {
          prev.count += 1;
          prev.ts = now;
        } else {
          consensusRef.current = { code: clean, count: 1, ts: now };
        }
        if (consensusRef.current.count < 2) {
          return;
        }
      }

      if (!debouncerRef.current.shouldAccept(clean)) return;
      onDetectRef.current({ rawValue: clean, format: fmt });
      if (!continuous) {
        setCameraState("paused");
      }
    },
    [continuous, paused],
  );

  useEffect(() => {
    if (paused) {
      stopCamera();
      setCameraState("paused");
      return;
    }

    let cancelled = false;
    setErrorMsg(null);
    setCameraState("starting");
    consensusRef.current = { code: "", count: 0, ts: 0 };

    async function start() {
      if (typeof window !== "undefined" && !window.isSecureContext) {
        const msg =
          "Live camera requires HTTPS (secure context). Use HTTPS, Cloudflare Tunnel, or upload/enter barcode manually below.";
        setCameraState("error");
        setErrorMsg(msg);
        onCameraError?.(msg);
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        const msg = "Camera API is unavailable in this browser. Use manual entry or image upload.";
        setCameraState("error");
        setErrorMsg(msg);
        onCameraError?.(msg);
        return;
      }

      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: facingMode },
            width: { ideal: 1920 },
            height: { ideal: 1080 },
          },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;

        const video = videoRef.current;
        if (!video) return;
        video.srcObject = stream;
        await video.play();

        // Apply continuous autofocus + optional slight zoom for sharp close-up barcode reading
        const track = stream.getVideoTracks()[0];
        if (track?.getCapabilities) {
          const caps = track.getCapabilities() as ExtendedTrackCapabilities;
          setTorchSupported(Boolean(caps?.torch));
          const advanced: Record<string, unknown>[] = [];
          if (Array.isArray(caps.focusMode) && caps.focusMode.includes("continuous")) {
            setFocusSupported(true);
            advanced.push({ focusMode: "continuous" });
          } else if (Array.isArray(caps.focusMode) && caps.focusMode.length > 0) {
            setFocusSupported(true);
          }
          if (caps.zoom && caps.zoom.max > caps.zoom.min) {
            const zRange = {
              min: caps.zoom.min,
              max: Math.min(caps.zoom.max, 4),
              step: caps.zoom.step || 0.1,
            };
            setZoomRange(zRange);
            const initialZoom = Math.min(zRange.max, Math.max(zRange.min, 1.5));
            setZoomVal(initialZoom);
            advanced.push({ zoom: initialZoom });
          }
          if (advanced.length > 0) {
            track.applyConstraints({ advanced: advanced as MediaTrackConstraintSet[] }).catch(() => undefined);
          }
        }

        const BD = (window as unknown as { BarcodeDetector?: new (opts: { formats: string[] }) => NativeBarcodeDetector })
          .BarcodeDetector;

        if (BD) {
          try {
            const detector = new BD({ formats: NATIVE_FORMATS });
            setEngineLabel("Native HD Detector");
            setCameraState("active");

            let busy = false;
            const tick = async () => {
              if (cancelled) return;
              if (video.readyState >= 2 && !busy) {
                busy = true;
                try {
                  const codes = await detector.detect(video);
                  if (codes.length > 0 && codes[0].rawValue) {
                    handleDecoded(codes[0].rawValue, codes[0].format || "UNKNOWN");
                  }
                } catch {
                  // ignore frame decode errors
                } finally {
                  busy = false;
                }
              }
              rafRef.current = requestAnimationFrame(() => void tick());
            };
            rafRef.current = requestAnimationFrame(() => void tick());
            return;
          } catch {
            // Fall through to ZXing if BarcodeDetector throws on format list
          }
        }

        // Cross-browser ZXing fallback (iOS Safari, Firefox, Desktop)
        setEngineLabel("ZXing HD Multi-Format");
        setCameraState("active");
        const reader = createZxingReader();
        const controls = await reader.decodeFromStream(stream, video, (result) => {
          if (cancelled || !result) return;
          handleDecoded(result.getText(), BarcodeFormat[result.getBarcodeFormat()] || "UNKNOWN");
        });
        if (cancelled) {
          controls.stop();
          return;
        }
        zxingControlsRef.current = controls;
      } catch (err) {
        if (cancelled) return;
        const name = err instanceof Error ? err.name : "";
        let msg = "Unable to start camera.";
        if (name === "NotAllowedError" || name === "PermissionDeniedError") {
          msg = "Camera permission denied. Allow camera access in browser settings and retry.";
        } else if (name === "NotFoundError" || name === "DevicesNotFoundError") {
          msg = "No camera found on this device. Use manual entry or image upload.";
        } else if (name === "NotReadableError") {
          msg = "Camera is in use by another app. Close other camera apps and retry.";
        } else if (err instanceof Error && err.message) {
          msg = err.message;
        }
        setCameraState("error");
        setErrorMsg(msg);
        onCameraError?.(msg);
      }
    }

    void start();
    return () => {
      cancelled = true;
      stopCamera();
    };
  }, [facingMode, paused, stopCamera, handleDecoded, onCameraError]);

  async function triggerRefocus() {
    const track = streamRef.current?.getVideoTracks()[0];
    if (!track || !focusSupported) return;
    try {
      await track.applyConstraints({ advanced: [{ focusMode: "single-shot" } as unknown as MediaTrackConstraintSet] });
      window.setTimeout(() => {
        track.applyConstraints({ advanced: [{ focusMode: "continuous" } as unknown as MediaTrackConstraintSet] }).catch(() => undefined);
      }, 450);
    } catch {
      // ignore
    }
  }

  async function handleZoomChange(nextZoom: number) {
    setZoomVal(nextZoom);
    const track = streamRef.current?.getVideoTracks()[0];
    if (!track) return;
    try {
      await track.applyConstraints({ advanced: [{ zoom: nextZoom } as unknown as MediaTrackConstraintSet] });
    } catch {
      // ignore
    }
  }

  async function toggleTorch() {
    const track = streamRef.current?.getVideoTracks()[0];
    if (!track || !torchSupported) return;
    const next = !torchOn;
    try {
      await track.applyConstraints({ advanced: [{ torch: next } as MediaTrackConstraintSet] });
      setTorchOn(next);
    } catch {
      // ignore unsupported torch toggle
    }
  }

  async function handleImageFile(file: File | undefined) {
    if (!file) return;
    const url = URL.createObjectURL(file);
    try {
      const reader = createZxingReader();
      const result = await reader.decodeFromImageUrl(url);
      if (result) {
        debouncerRef.current.reset();
        onDetectRef.current({
          rawValue: result.getText(),
          format: BarcodeFormat[result.getBarcodeFormat()] || "IMAGE",
        });
      }
    } catch {
      setErrorMsg("No readable QR or barcode found in the selected image.");
    } finally {
      URL.revokeObjectURL(url);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  function submitManual(e: React.FormEvent) {
    e.preventDefault();
    const val = manualCode.trim();
    if (!val) return;
    debouncerRef.current.reset();
    onDetectRef.current({ rawValue: val, format: "MANUAL" });
    setManualCode("");
  }

  return (
    <div className="scanner-cam-wrap">
      <div
        className="position-relative bg-dark rounded-3 overflow-hidden"
        style={{ minHeight: compact ? 210 : 300, maxHeight: compact ? 280 : "52dvh" }}
        onClick={() => void triggerRefocus()}
      >
        <video
          ref={videoRef}
          playsInline
          muted
          autoPlay
          className="w-100 h-100 object-fit-cover"
          style={{ display: cameraState === "error" ? "none" : "block", minHeight: compact ? 210 : 300 }}
        />

        {cameraState === "active" && (
          <div
            className="position-absolute top-0 start-0 w-100 h-100 d-flex align-items-center justify-content-center"
            style={{ pointerEvents: "none" }}
          >
            <div
              style={{
                width: "76%",
                maxWidth: 320,
                height: compact ? 110 : 150,
                border: "2px solid rgba(56, 189, 248, 0.9)",
                borderRadius: 12,
                boxShadow: "0 0 0 9999px rgba(0, 0, 0, 0.35)",
              }}
            />
          </div>
        )}

        {cameraState === "error" && (
          <div className="p-4 text-center text-white d-flex flex-column align-items-center justify-content-center" style={{ minHeight: compact ? 210 : 260 }}>
            <div className="fw-semibold mb-1">Camera Unavailable</div>
            <div className="small text-white-50 mb-3" style={{ maxWidth: 340 }}>
              {errorMsg}
            </div>
            <button
              type="button"
              className="btn btn-sm btn-outline-light"
              onClick={(e) => {
                e.stopPropagation();
                fileInputRef.current?.click();
              }}
            >
              Scan from Photo / Image
            </button>
          </div>
        )}

        <div
          className="position-absolute top-0 start-0 end-0 d-flex justify-content-between align-items-center p-2"
          onClick={(e) => e.stopPropagation()}
        >
          <span className="badge bg-dark bg-opacity-75 text-light fw-normal">{engineLabel}</span>
          <div className="d-flex gap-1">
            {focusSupported && (
              <button
                type="button"
                className="btn btn-sm btn-dark bg-opacity-75 text-white"
                onClick={() => void triggerRefocus()}
                title="Tap to Refocus"
              >
                Focus
              </button>
            )}
            {torchSupported && (
              <button
                type="button"
                className={`btn btn-sm ${torchOn ? "btn-warning" : "btn-dark bg-opacity-75 text-white"}`}
                onClick={toggleTorch}
                title="Toggle Flashlight"
              >
                {torchOn ? "Flash On" : "Flash"}
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm btn-dark bg-opacity-75 text-white"
              onClick={() => setFacingMode((m) => (m === "environment" ? "user" : "environment"))}
              title="Switch Camera"
            >
              Flip
            </button>
          </div>
        </div>
      </div>

      {zoomRange && (
        <div className="d-flex align-items-center gap-2 mt-2 px-1 small text-muted">
          <span>Zoom: {zoomVal.toFixed(1)}x</span>
          <input
            type="range"
            className="form-range flex-grow-1"
            min={zoomRange.min}
            max={zoomRange.max}
            step={zoomRange.step}
            value={zoomVal}
            onChange={(e) => void handleZoomChange(parseFloat(e.target.value))}
          />
        </div>
      )}

      <div className="d-flex gap-2 mt-2 align-items-center">
        <form onSubmit={submitManual} className="d-flex gap-2 flex-grow-1">
          <input
            type="text"
            className="form-control form-control-sm"
            placeholder="Manual barcode / GTIN entry…"
            value={manualCode}
            onChange={(e) => setManualCode(e.target.value)}
          />
          <button type="submit" className="btn btn-sm btn-brand text-nowrap">
            Add
          </button>
        </form>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          capture="environment"
          className="d-none"
          onChange={(e) => void handleImageFile(e.target.files?.[0])}
        />
        <button
          type="button"
          className="btn btn-sm btn-outline-secondary text-nowrap"
          onClick={() => fileInputRef.current?.click()}
          title="Scan barcode from an image file"
        >
          Photo
        </button>
      </div>
    </div>
  );
}
