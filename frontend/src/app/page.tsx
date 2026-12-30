export default function HomePage() {
  return (
    <main style={{ maxWidth: 720, margin: "0 auto" }}>
      <h1>OpsLedger</h1>
      <p>
        Backend API scaffold is ready. Connect to{" "}
        <code>{process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/health</code>{" "}
        to verify service health.
      </p>
    </main>
  );
}
