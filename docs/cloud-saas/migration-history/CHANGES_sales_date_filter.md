# Sales History date filter — kya update kiya

Base: repo_a8272ee (uploaded zip). Sirf 5 files touch hui hain, baaki sab same.

## Files
| File | Type | Kya hua |
|---|---|---|
| `backend/app/core/date_filter.py` | NEW | local date -> UTC [start, end) range (`sale_date_bounds`), query me lagane ka helper (`filter_sales_by_bounds`) |
| `backend/app/routers/sales.py` | EDIT | `GET /api/sales` pe optional `date_from`, `date_to`, `tz_offset` params. Params nahi to purana behaviour |
| `backend/app/routers/export.py` | EDIT | `GET /api/export/sales-csv` pe same 3 optional params (sirf `export_sales_csv` function + imports) |
| `backend/tests/test_client_sales_date_filter.py` | NEW | 6 tests |
| `frontend/src/pages/SalesPage.tsx` | EDIT | date dropdown (default Today), custom range, summary, CSV same range |

## Behaviour
- Page khulte hi sirf aaj ke bills. Dropdown: Today / Yesterday / Last 7 days / This month / All time / Custom range.
- Search date range ke andar chalta hai. Empty ho to "Show all dates" button.
- Date = local din (India me IST). Browser `tz_offset` bhejta hai, backend UTC range banata hai, to raat 12:30 AM ka bill sahi din me aata hai.
- Galat date / From > To / bada offset = 400 `{success:false,error}`.

## Merge ke liye (dusre session ke saath)
- Shared files me conflict ka chance: `sales.py` aur `export.py` (agar dusra feature billing / export chhooye) aur `SalesPage.tsx`. Baaki 2 file nayi hain, conflict nahi.
- `sales.py` me changes: imports (2 line), docstring ki 1 line, `list_sales` function.
- `export.py` me changes: imports (3 line), docstring ki 1 line, `export_sales_csv` function.
- Agar conflict aaye to patch file se dekho: `sales_date_filter.patch` (a/ b/ paths, repo root se).
- PROJECT_DOCS.md / MIGRATION_TRACKER.md / msg.txt JAAN-BUJHKAR nahi chhue (conflict se bachne ke liye). Dono features merge hone ke baad docs me ye line daal dena:
  `Sales History: date filter (default today) — GET /api/sales and /api/export/sales-csv accept date_from, date_to (local YYYY-MM-DD, inclusive) and tz_offset (JS getTimezoneOffset); core/date_filter.py.`

## Verify (maine nahi chala paya — sandbox me packages/network nahi the)
- Python files `py_compile` se compile hui; UTC-range ka math haath se check kiya (IST 12 Oct = 11 Oct 18:30Z -> 12 Oct 18:30Z).
- TSX me syntax errors nahi; full `tsc` nahi chala (node_modules nahi).
- Tum chalao (PowerShell, `backend` folder se):
  `python -m pytest tests/test_client_sales_date_filter.py tests/test_client_sales.py tests/test_client_dashboard_reports_export.py -q`
- Frontend (`frontend` folder se): `npm run typecheck` phir `npm run build`
- Browser check: Sales tab kholo -> sirf aaj ke bills; "Yesterday"/"Custom range" badlo; CSV dabao -> file me wahi range.

## Commit
`git add` ye 5 files, phir `git commit -F COMMIT_MSG_sales_date_filter.txt` (file repo root me rakh ke, ya full path do). Repo ka purana `msg.txt` overwrite mat karna.
