// In-layout stand-in for a client-portal screen whose React page is not built yet (see MIGRATION_TRACKER.md).
export default function ComingSoon({ title, step }: { title: string; step: string }) {
  return (
    <div className="card-s p-4 bg-white">
      <h6 className="fw-bold mb-1">{title}</h6>
      <p className="text-muted small mb-0">Abhi bana nahi — {step} in MIGRATION_TRACKER.md</p>
    </div>
  );
}
