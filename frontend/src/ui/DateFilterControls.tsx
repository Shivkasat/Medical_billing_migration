import { todayStr } from "../lib/format";
import { PRESETS, type DateFilter, type Preset } from "../lib/dateFilter";

// The preset dropdown + (for "Custom range") From / To inputs. Renders bootstrap columns: put it inside a `.row`.
export default function DateFilterControls({ f }: { f: DateFilter }) {
  return (
    <>
      <div className="col-12 col-sm-4 col-md-3">
        <select className="form-select" aria-label="Date filter" value={f.preset} onChange={(e) => f.pickPreset(e.target.value as Preset)}>
          {PRESETS.map((p) => (
            <option key={p.key} value={p.key}>
              {p.label}
            </option>
          ))}
        </select>
      </div>
      {f.preset === "custom" && (
        <>
          <div className="col-6 col-sm-4 col-md-3">
            <input type="date" className="form-control" aria-label="From date" value={f.customFrom} max={todayStr()} onChange={(e) => f.changeFrom(e.target.value)} />
          </div>
          <div className="col-6 col-sm-4 col-md-3">
            <input type="date" className="form-control" aria-label="To date" value={f.customTo} max={todayStr()} onChange={(e) => f.changeTo(e.target.value)} />
          </div>
        </>
      )}
    </>
  );
}
