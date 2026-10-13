import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

// Plain-React stand-in for the Bootstrap modals of the legacy page (`.modal.fade` + `.modal-dialog-centered`):
// same Bootstrap classes / markup, but no Bootstrap JS (not bundled) — close on Escape, backdrop click, or X.
export default function Modal({
  title,
  titleClassName,
  size,
  onClose,
  footer,
  children,
}: {
  title: ReactNode;
  titleClassName?: string;
  /** Bootstrap modal size, e.g. "lg" (legacy product modal), "xl" (permission grid). */
  size?: "lg" | "xl";
  onClose: () => void;
  footer: ReactNode;
  children: ReactNode;
}) {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
    };
    document.addEventListener("keydown", onKey);
    document.body.classList.add("modal-open");
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.classList.remove("modal-open");
    };
  }, []);

  return createPortal(
    <>
      <div
        className="modal fade show"
        style={{ display: "block" }}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget) onClose();
        }}
      >
        <div className={`modal-dialog${size ? ` modal-${size}` : ""} modal-dialog-centered`}>
          <div className="modal-content">
            <div className="modal-header">
              <h5 className={`modal-title${titleClassName ? ` ${titleClassName}` : ""}`}>{title}</h5>
              <button type="button" className="btn-close" aria-label="Close" onClick={onClose} />
            </div>
            {children}
            <div className="modal-footer">{footer}</div>
          </div>
        </div>
      </div>
      <div className="modal-backdrop fade show" />
    </>,
    document.body,
  );
}
