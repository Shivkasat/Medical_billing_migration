import { Route, Routes } from "react-router-dom";
import StatusPage from "./pages/StatusPage";
import Placeholder from "./pages/Placeholder";

// Route map = the three portals of the old Flask app.
// Each placeholder is replaced by real pages in the step named in MIGRATION_TRACKER.md.
export default function App() {
  return (
    <Routes>
      <Route path="/" element={<StatusPage />} />
      <Route path="/login" element={<Placeholder title="Client login" step="Step 8b" />} />
      <Route path="/superadmin/*" element={<Placeholder title="Super Admin portal" step="Step 9a" />} />
      <Route path="/sales/*" element={<Placeholder title="Sales portal" step="Step 9b" />} />
      <Route path="*" element={<Placeholder title="Page not found" step="" />} />
    </Routes>
  );
}
