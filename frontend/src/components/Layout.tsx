import { NavLink, Outlet } from "react-router-dom";

const LINKS = [
  { to: "/", label: "Overview", end: true },
  { to: "/data", label: "Data & quality" },
  { to: "/backtest", label: "New backtest" },
  { to: "/runs", label: "Runs" },
];

export function RiskNotice() {
  return (
    <aside className="risk" role="note" aria-label="Risk notice">
      <strong>⚠ Not financial advice.</strong>
      <span>
        Educational research on historical, synthetic data. Results are hypothetical and include only the costs shown.
        Historical performance does not predict future results. This tool cannot trade: no broker, no orders, no account
        credentials.
      </span>
    </aside>
  );
}

export function Layout() {
  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <span className="brand">Research &amp; risk lab</span>
        <span className="muted small">Synthetic market data · read-only research</span>
        <nav className="nav" aria-label="Main">
          {LINKS.map((l) => (
            <NavLink key={l.to} to={l.to} end={l.end}>
              {l.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main id="main" className="main">
        <RiskNotice />
        <Outlet />
        <footer className="app-credit">
          Created and maintained by Manikanth Olapuwar ·{" "}
          <a href="https://github.com/olapuwarmanikanth-dev/financial-research-risk-assistant">Source on GitHub</a> · MIT License
        </footer>
      </main>
    </>
  );
}
