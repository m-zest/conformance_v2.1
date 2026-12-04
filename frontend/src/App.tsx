import { createContext, FormEvent, useCallback, useContext, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import {
  Activity as ActivityIcon, Bell, Boxes, ClipboardList, Eye, ExternalLink, FileCheck2, KeyRound, LayoutDashboard, Leaf, LogOut,
  Menu, Moon, Radar, ScrollText, Settings as SettingsIcon, ShieldCheck, SlidersHorizontal, Sparkles, Sun, Users,
} from "lucide-react";
import { api, useApi } from "./api";
import { Avatar, ErrorBox } from "./components/ui";
import { Brand } from "./components/Logo";
import Overview from "./pages/Overview";
import Alerts from "./pages/Alerts";
import ActivityPage from "./pages/Activity";
import { People, Person } from "./pages/People";
import Tools from "./pages/Tools";
import Copilot from "./pages/Copilot";
import Policies from "./pages/Policies";
import Inventory from "./pages/Inventory";
import RequestForm from "./pages/RequestForm";
import RequestTrack from "./pages/RequestTrack";
import ReviewPortal from "./pages/ReviewPortal";
import Audit from "./pages/Audit";
import SettingsPage from "./pages/Settings";
import Sustainability from "./pages/Sustainability";
import SustainabilityMethod from "./pages/SustainabilityMethod";
import SustainabilityExplained from "./pages/SustainabilityExplained";

export interface Me { id: string; email: string; name: string; role: "admin" | "analyst" | "auditor"; default_password: boolean }
const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext)!;

export function useTheme(): [string, () => void] {
  const read = () => {
    try { return localStorage.getItem("conformance-theme"); } catch { return null; }
  };
  const system = () => (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const [theme, setTheme] = useState<string>(() => read() ?? system());
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try { localStorage.setItem("conformance-theme", next); } catch { /* preference is not persisted */ }
  };
  return [theme, toggle];
}

function Login({ onSignedIn }: { onSignedIn: (me: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/auth/login", { body: { email, password } });
      onSignedIn(await api<Me>("/auth/me"));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login">
      <aside className="login-aside">
        <Brand />
        <h1>Every AI request in the company, governed and on record.</h1>
        <ul>
          <li><ShieldCheck size={17} /><span><strong>Control what leaves.</strong> Card numbers, IDs and credentials are masked or blocked before they reach a model provider.</span></li>
          <li><Eye size={17} /><span><strong>See who uses what.</strong> Usage, sensitive content and cost per person, team and tool, including Microsoft 365 and GitHub Copilot.</span></li>
          <li><FileCheck2 size={17} /><span><strong>Prove it.</strong> A signed, tamper-evident record of every interaction and every administrative change.</span></li>
        </ul>
        <div className="foot">Traces, cost, models and evaluations are in Conformance Observability, built on OpenLIT.</div>
      </aside>
      <main className="login-main">
        <div className="login-card">
          <h2>Sign in</h2>
          <p className="muted" style={{ fontSize: 13, marginTop: 2 }}>Use your governance console account.</p>
          <form onSubmit={submit}>
            <label className="field"><span className="label">Email</span>
              <input className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
            </label>
            <label className="field"><span className="label">Password</span>
              <input className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <ErrorBox message={error} />
            <button className="btn primary" disabled={busy}>{busy ? "Signing in" : "Sign in"}</button>
          </form>
        </div>
      </main>
    </div>
  );
}

interface NavItem { to: string; text: string; icon: typeof LayoutDashboard; end?: boolean; count?: boolean }
const NAV: { label: string; items: NavItem[] }[] = [
  { label: "Monitor", items: [
    { to: "/", text: "Overview", icon: LayoutDashboard, end: true },
    { to: "/alerts", text: "Alerts", icon: Bell, count: true },
    { to: "/activity", text: "Activity", icon: ActivityIcon },
    { to: "/people", text: "People", icon: Users },
    { to: "/sustainability", text: "Sustainability", icon: Leaf },
  ] },
  { label: "Coverage", items: [
    { to: "/tools", text: "Tools", icon: Boxes },
    { to: "/copilot", text: "Copilot", icon: Sparkles },
  ] },
  { label: "Govern", items: [
    { to: "/inventory", text: "AI inventory", icon: ClipboardList },
    { to: "/policies", text: "Policies", icon: SlidersHorizontal },
    { to: "/audit", text: "Audit", icon: ScrollText },
  ] },
  { label: "System", items: [{ to: "/settings", text: "Settings", icon: SettingsIcon }] },
];

function crumbsFor(path: string): [string, string] {
  for (const group of NAV) {
    for (const item of group.items) {
      const match = item.end ? path === item.to : path === item.to || path.startsWith(item.to + "/");
      if (match) return [group.label, path.startsWith("/people/") ? "Person" : path === "/sustainability/method" ? "Methodology" : path === "/sustainability/explained" ? "Where the numbers come from" : item.text];
    }
  }
  return ["Monitor", "Overview"];
}

function Shell({ me, onSignOut }: { me: Me; onSignOut: () => void }) {
  const [theme, toggleTheme] = useTheme();
  const [navOpen, setNavOpen] = useState(false);
  const location = useLocation();
  const alerts = useApi<any>("/alerts?status=open&limit=1", 30000);
  const system = useApi<any>("/settings/system");
  const openCount = alerts.data?.counts?.open ?? 0;
  const demo = system.data?.demo;
  const openlit: string | undefined = system.data?.telemetry?.openlit_url || undefined;
  const [group, page] = crumbsFor(location.pathname);
  useEffect(() => setNavOpen(false), [location.pathname]);

  return (
    <div className={`shell ${navOpen ? "nav-open" : ""}`}>
      {navOpen && <div className="nav-scrim" onClick={() => setNavOpen(false)} />}
      <nav className="sidebar" aria-label="Main">
        <Brand />
        {NAV.map((g) => (
          <div className="nav-group" key={g.label}>
            <div className="nav-label">{g.label}</div>
            {g.items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                <item.icon size={16} />
                {item.text}
                {item.count && openCount > 0 && <span className="nav-count" aria-label={`${openCount} open alerts`}>{openCount}</span>}
              </NavLink>
            ))}
            {g.label === "Coverage" && openlit && (
              <a className="nav-item" href={openlit} target="_blank" rel="noopener">
                <Radar size={16} />Observability<ExternalLink size={13} className="ext" />
              </a>
            )}
          </div>
        ))}
        <div className="sidebar-foot">
          <div className="account">
            <Avatar name={me.name || me.email} />
            <div className="grow truncate">
              <div className="who truncate">{me.name || me.email}</div>
              <div className="role">{me.role}</div>
            </div>
            <button className="rail-btn" onClick={onSignOut} aria-label="Sign out" title="Sign out"><LogOut size={15} /></button>
          </div>
        </div>
      </nav>
      <div className="main">
        <header className="topbar">
          <button className="btn ghost icon menu-btn" onClick={() => setNavOpen(true)} aria-label="Open navigation"><Menu size={18} /></button>
          <div className="crumbs">
            <span className="group">{group}</span><span className="sep">/</span><strong>{page}</strong>
          </div>
          <div className="spacer" />
          {demo?.data && <span className="env-chip" title={`Synthetic activity for the fictional company ${demo.data.company}`}><span className="dot" />Demo<span className="label-wide">data</span></span>}
          {openlit && (
            <a className="btn sm" href={openlit} target="_blank" rel="noopener" title="Open Observability: traces, cost, models and evaluations">
              <Radar size={14} /><span className="label-wide">Observability</span><ExternalLink size={12} />
            </a>
          )}
          <button className="btn ghost icon" onClick={toggleTheme} aria-label="Switch colour theme" title="Switch colour theme">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </header>
        {me.default_password && (
          <div className="banner"><KeyRound size={15} />
            The administrator account still uses the default password. Change it under Settings before anyone else gets access.
          </div>
        )}
        <main className="page">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/alerts" element={<Alerts />} />
            <Route path="/alerts/:id" element={<Alerts />} />
            <Route path="/activity" element={<ActivityPage />} />
            <Route path="/people" element={<People />} />
            <Route path="/people/:id" element={<Person />} />
            <Route path="/tools" element={<Tools />} />
            <Route path="/copilot" element={<Copilot />} />
            <Route path="/inventory" element={<Inventory />} />
            <Route path="/policies" element={<Policies />} />
            <Route path="/audit" element={<Audit />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/sustainability" element={<Sustainability />} />
            <Route path="/sustainability/method" element={<SustainabilityMethod />} />
            <Route path="/sustainability/explained" element={<SustainabilityExplained />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const refresh = useCallback(() => {
    api<Me>("/auth/me").then(setMe).catch(() => setMe(null));
  }, []);
  useEffect(() => {
    refresh();
    const signedOut = () => setMe(null);
    window.addEventListener("conformance:signed-out", signedOut);
    return () => window.removeEventListener("conformance:signed-out", signedOut);
  }, [refresh]);
  useTheme();
  const location = useLocation();
  // Public pages: no console account needed. The two personal pages carry their token in the URL fragment.
  if (location.pathname.startsWith("/request/track")) return <RequestTrack />;
  if (location.pathname.startsWith("/request")) return <RequestForm />;
  if (location.pathname.startsWith("/review")) return <ReviewPortal />;
  if (me === undefined) return null;
  if (me === null) return <Login onSignedIn={setMe} />;
  const signOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    setMe(null);
  };
  return <MeContext.Provider value={me}><Shell me={me} onSignOut={signOut} /></MeContext.Provider>;
}
