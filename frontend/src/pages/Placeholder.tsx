import { Link } from "react-router-dom";

export default function Placeholder({ title }: { title: string }) {
  return (
    <div className="container py-5" style={{ maxWidth: 640 }}>
      <h1 className="h4">{title}</h1>
      <Link to="/">← Back</Link>
    </div>
  );
}
