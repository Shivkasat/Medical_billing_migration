import type { InputHTMLAttributes, ReactNode } from "react";

// One legacy form row: <div class=wrap><label class="form-label">…</label><input class="form-control">…</div>.
// `wrap` is the legacy wrapper class (e.g. "mb-2", "col-6 col-md-3"); other props go to the <input> / <textarea>.
type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "className" | "id"> & {
  id: string;
  label: ReactNode;
  wrap?: string;
  as?: "input" | "textarea";
  rows?: number;
  value: string;
  onChange: (e: { target: { value: string } }) => void;
};

export default function Field({ id, label, wrap, as = "input", rows, ...rest }: Props) {
  return (
    <div className={wrap}>
      <label className="form-label" htmlFor={id}>
        {label}
      </label>
      {as === "textarea" ? (
        <textarea id={id} className="form-control" rows={rows} value={rest.value} onChange={rest.onChange} />
      ) : (
        <input id={id} className="form-control" {...rest} />
      )}
    </div>
  );
}
