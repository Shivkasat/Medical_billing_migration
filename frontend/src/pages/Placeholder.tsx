import { Link } from "react-router-dom";

export default function Placeholder({ title, step }: { title: string; step: string }) {
  return (
    <div className="container py-5" style={{ maxWidth: 640 }}>
      <h1 className="h4">{title}</h1>
      {step && <p className="text-muted">Abhi bana nahi — {step} in MIGRATION_TRACKER.md</p>}
      <Link to="/">← Back</Link>
    </div>
  );
}
