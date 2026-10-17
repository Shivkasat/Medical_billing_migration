import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";

// Config section F-b: a small type-ahead for table cells (Bill Entry: Item and Mfg) and forms.
//  * PREFIX match (case-insensitive) on any of the keys an item gives (e.g. code OR name) - not "contains".
//  * The list is `position: fixed` (rendered in <body>, placed from the input's rectangle), so a table's `overflow-x: auto`
//    never cuts it off. It follows the input on scroll / resize.
//  * ArrowUp / ArrowDown move, Enter picks (and is NOT passed on to the cell's own onKeyDown while the list is open),
//    Escape / click outside closes. With the list closed every key goes to `onKeyDown` as usual.
//  * Free text stays allowed: typing something that is not in the list just calls `onText`.
// The old ui/ProductAutocomplete.tsx (contains-match, used by Billing and the single-item purchase form) is untouched.
export interface TypeAheadProps<T> {
  items: readonly T[];
  /** Strings that are matched by prefix, e.g. [code, name]. */
  keysOf: (item: T) => readonly string[];
  /** Main text of a row in the list (and what the picker usually writes into the input). */
  labelOf: (item: T) => string;
  /** Optional grey text after the label. */
  hintOf?: (item: T) => string;
  rowKey: (item: T) => string | number;
  text: string;
  onText: (text: string) => void;
  onPick: (item: T) => void;
  onKeyDown?: (e: KeyboardEvent<HTMLInputElement>) => void;
  limit?: number;
  id?: string;
  className?: string;
  style?: CSSProperties;
  placeholder?: string;
  dataCell?: string;
}

export function prefixMatches<T>(items: readonly T[], keysOf: (item: T) => readonly string[], text: string, limit = 12): T[] {
  const q = text.trim().toLowerCase();
  if (!q) return [];
  const out: T[] = [];
  for (const it of items) {
    if (keysOf(it).some((k) => (k || "").toLowerCase().startsWith(q))) {
      out.push(it);
      if (out.length >= limit) break;
    }
  }
  return out;
}

export default function TypeAhead<T>({
  items, keysOf, labelOf, hintOf, rowKey, text, onText, onPick, onKeyDown, limit = 12, id, className, style, placeholder, dataCell,
}: TypeAheadProps<T>) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [rect, setRect] = useState<{ top: number; left: number; width: number } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const matches = open ? prefixMatches(items, keysOf, text, limit) : [];
  const shown = matches.length > 0;

  function place() {
    const r = input.current?.getBoundingClientRect();
    if (r) setRect({ top: r.bottom, left: r.left, width: r.width });
  }

  useLayoutEffect(() => {
    if (shown) place();
  }, [shown, text]);

  useEffect(() => {
    if (!shown) return;
    const onMove = () => place();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (input.current?.contains(t) || list.current?.contains(t)) return;
      setOpen(false);
    };
    window.addEventListener("scroll", onMove, true);
    window.addEventListener("resize", onMove);
    document.addEventListener("mousedown", onDown);
    return () => {
      window.removeEventListener("scroll", onMove, true);
      window.removeEventListener("resize", onMove);
      document.removeEventListener("mousedown", onDown);
    };
  }, [shown]);

  function pick(item: T) {
    onPick(item);
    setOpen(false);
  }

  function keyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (shown) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setActive((i) => Math.min(i + 1, matches.length - 1));
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setActive((i) => Math.max(i - 1, 0));
        return;
      }
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        pick(matches[Math.min(active, matches.length - 1)]);
        return;
      }
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
        return;
      }
    }
    onKeyDown?.(e);
  }

  return (
    <>
      <input
        ref={input}
        id={id}
        className={className}
        style={style}
        placeholder={placeholder}
        data-cell={dataCell}
        autoComplete="off"
        value={text}
        onChange={(e) => {
          onText(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onBlur={() => setOpen(false)} // list rows use onMouseDown + preventDefault, so a click on a row never blurs first
        onKeyDown={keyDown}
      />
      {shown &&
        rect &&
        createPortal(
          <div
            ref={list}
            role="listbox"
            style={{
              position: "fixed",
              top: rect.top + 2,
              left: rect.left,
              minWidth: Math.max(rect.width, 220),
              maxHeight: 240,
              overflowY: "auto",
              zIndex: 2000,
              background: "#fff",
              border: "1px solid #d1d5db",
              borderRadius: 8,
              boxShadow: "0 4px 12px rgba(0,0,0,.15)",
            }}
          >
            {matches.map((m, i) => (
              <div
                key={rowKey(m)}
                role="option"
                aria-selected={i === active}
                className={`px-2 py-1${i === active ? " bg-light" : ""}`}
                style={{ cursor: "pointer", fontSize: ".85rem", background: i === active ? "#eef2ff" : undefined }}
                onMouseEnter={() => setActive(i)}
                onMouseDown={(e) => {
                  e.preventDefault(); // keep the input focused
                  pick(m);
                }}
              >
                <span className="fw-semibold">{labelOf(m)}</span>
                {hintOf && hintOf(m) ? <span className="text-muted ms-2">{hintOf(m)}</span> : null}
              </div>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}
