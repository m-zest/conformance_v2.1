import { useEffect, useState } from "react";
import { ArrowLeft, CircleAlert, Eye, Inbox, MessageSquareReply, RefreshCw } from "lucide-react";
import { api } from "../api";
import { Brand } from "../components/Logo";
import { DecisionBadge, ReviewBadge } from "../components/inventory";
import { ErrorBox, Note, Segmented } from "../components/ui";
import { ago, fullDateTime, num } from "../format";

const OPTIONS: [string, string, string][] = [
  ["approved", "Approve", "No objections from our team"],
  ["changes_requested", "Request changes", "Something must change before we can approve"],
  ["rejected", "Reject", "This should not go ahead"],
  ["not_applicable", "Not applicable", "Nothing for our team to review"],
];

function usePortal<T>(path: string | null, token: string, pollMs = 30000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<{ status?: number; message: string } | null>(null);
  const load = async () => {
    if (!path) return;
    try {
      setData(await api<T>(path, { token }));
      setError(null);
    } catch (e) {
      setError({ status: (e as any).status, message: (e as Error).message });
    }
  };
  useEffect(() => {
    setData(null);
    load();
    const timer = window.setInterval(() => document.visibilityState === "visible" && load(), pollMs);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, token]);
  return { data, error, reload: load, setData };
}

function Invalid({ message }: { message: string }) {
  return (
    <div className="portal-invalid card">
      <CircleAlert size={22} />
      <div>
        <h2>This link cannot be used</h2>
        <p className="secondary">{message}</p>
      </div>
    </div>
  );
}

function DecisionForm({ c, team, token, onSaved }: { c: any; team: string; token: string; onSaved: (d: any) => void }) {
  const mine = c.reviews.find((r: any) => r.team === team);
  const [status, setStatus] = useState<string>(mine?.status === "pending" ? "" : mine?.status ?? "");
  const [note, setNote] = useState("");
  const [share, setShare] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => setShare(status === "changes_requested" || status === "rejected"), [status]);
  const needsNote = status === "changes_requested" || status === "rejected";
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api(`/review/cases/${c.id}/decision`, { token, body: { status, note, share_note: share } }));
      setNote("");
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2500);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card portal-decide">
      <div className="portal-decide-head">
        <h3>Decision for the {team} team</h3>
        {mine && mine.status !== "pending"
          ? <span className="muted">Recorded {ago(mine.decided_at)} by {mine.reviewer}. You can change it.</span>
          : <span className="muted">Not decided yet.</span>}
      </div>
      <div className="choices cols" role="radiogroup" aria-label={`${team} decision`}>
        {OPTIONS.map(([value, label, hint]) => (
          <label key={value} className={`choice ${status === value ? "checked" : ""}`}>
            <input type="radio" name="decision" checked={status === value} onChange={() => setStatus(value)} />
            <span>{label}<span className="hint">{hint}</span></span>
          </label>
        ))}
      </div>
      <label className="field">
        <span className="label">{needsNote ? (status === "rejected" ? "Why the request is rejected (required)" : "What must change (required)") : "Note (optional)"}</span>
        <textarea className="textarea" rows={3} value={note} onChange={(e) => setNote(e.target.value)}
          placeholder={needsNote ? "Be specific, so the requester knows what to do" : "Conditions, remarks, or anything the other teams should know"} />
      </label>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
        <label className="share-toggle"><input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} />Show this note to the requester</label>
        <div className="row">
          {saved && <span className="tag-shared">Saved</span>}
          <button className="btn primary" onClick={save} disabled={busy || !status || (needsNote && !note.trim())}>
            {busy ? "Saving" : `Save ${team} decision`}
          </button>
        </div>
      </div>
      <ErrorBox message={error} />
    </section>
  );
}

function Discussion({ c, token, onSaved }: { c: any; token: string; onSaved: (d: any) => void }) {
  const [text, setText] = useState("");
  const [share, setShare] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const post = async () => {
    setError(null);
    try {
      onSaved(await api(`/review/cases/${c.id}/comments`, { token, body: { text, share } }));
      setText("");
      setShare(false);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <section className="card portal-section">
      <h3>Discussion and history</h3>
      <ul className="timeline">
        {c.comments.map((m: any) => (
          <li key={m.id}>
            <span style={{ fontWeight: 500 }}>{m.author}</span>
            {m.team && <span className="chip" style={{ marginLeft: 6 }}>{m.team}</span>}
            {m.kind === "requester" && <span className="tag-requester" style={{ marginLeft: 6 }}><MessageSquareReply size={12} />Requester</span>}
            {m.kind !== "requester" && m.shared && <span className="tag-shared" style={{ marginLeft: 6 }}><Eye size={12} />Shared</span>}
            <span className="muted"> {fullDateTime(m.ts)}</span>
            <div className={m.kind === "comment" || m.kind === "requester" ? "" : "secondary"} style={{ whiteSpace: "pre-wrap" }}>{m.text}</div>
          </li>
        ))}
      </ul>
      <div className="stack-sm">
        <textarea className="textarea" rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask a question or add a remark for the other teams" />
        <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
          <label className="share-toggle"><input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} />Also show it to the requester</label>
          <button className="btn" onClick={post} disabled={!text.trim()}>Post comment</button>
        </div>
        <ErrorBox message={error} />
      </div>
    </section>
  );
}

function Detail({ id, team, token, onBack, onChanged }: { id: string; team: string; token: string; onBack: () => void; onChanged: () => void }) {
  const { data: c, error, setData } = usePortal<any>(`/review/cases/${id}`, token);
  if (error && !c) return <ErrorBox message={error.message} />;
  if (!c) return <div className="portal-loading muted">Loading the request</div>;
  const saved = (d: any) => { setData(d); onChanged(); };
  return (
    <div className="stack">
      <button className="btn ghost portal-back" onClick={onBack}><ArrowLeft size={15} />All requests</button>
      <section className="card portal-section">
        <div className="portal-title">
          <div className="grow">
            <h2>{c.name}</h2>
            <div className="muted"><span className="mono">{c.ref}</span> · requested by {c.owner_name || c.owner_email}{c.department ? `, ${c.department}` : ""} · {fullDateTime(c.created_at)}</div>
          </div>
          <DecisionBadge decision={c.decision} />
        </div>
        {c.flags.length > 0 && (
          <div className="chips" style={{ marginTop: 10 }}>{c.flags.map((f: string) => <span key={f} className="badge high">{f}</span>)}</div>
        )}
        <p className="portal-purpose">{c.purpose}</p>
        <div className="portal-teams">
          {c.reviews.map((r: any) => (
            <div key={r.team} className={`portal-team ${r.team === team ? "mine" : ""}`}>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>{r.team}</strong><ReviewBadge status={r.status} short />
              </div>
              {r.reviewer && <div className="muted" style={{ fontSize: 12 }}>{r.reviewer}, {ago(r.decided_at)}</div>}
              {r.note && <div className="secondary" style={{ fontSize: 13 }}>{r.note}</div>}
            </div>
          ))}
        </div>
      </section>

      <DecisionForm key={`${c.id}-${c.my_status}`} c={c} team={team} token={token} onSaved={saved} />

      <section className="card portal-section">
        <h3>The request</h3>
        <dl className="kv">
          <dt>AI system</dt><dd>{[c.ai_system, c.vendor].filter(Boolean).join(", ") || <span className="muted">Not given</span>}</dd>
          <dt>Used by or shown to</dt><dd>{c.audience}{c.expected_users && `, about ${c.expected_users} people`}</dd>
          <dt>Stage</dt><dd>{c.stage_label}</dd>
          <dt>Data it will use</dt>
          <dd>{c.data_categories.length ? <span className="chips">{c.data_categories.map((d: string) => <span key={d} className="chip">{d}</span>)}</span> : <span className="muted">Not given</span>}</dd>
          <dt>Personal data details</dt><dd>{c.pii_details || <span className="muted">None given</span>}</dd>
          <dt>Decisions about people</dt><dd>{c.automated_decisions ? <span className="badge high">Yes</span> : "No"}</dd>
          <dt>Human oversight</dt><dd>{c.human_oversight || <span className="muted">Not described</span>}</dd>
          <dt>Risk class</dt><dd>{c.risk_label}</dd>
          <dt>Requester</dt><dd>{c.owner_name}{c.owner_email && <span className="muted"> ({c.owner_email})</span>}</dd>
          {c.tool && <><dt>Connected tool</dt><dd>{c.tool}</dd></>}
          {c.usage && <><dt>Use in the last 30 days</dt><dd>{num(c.usage.interactions)} requests by {c.usage.users} people, {c.usage.flagged} with sensitive content, {c.usage.blocked} blocked</dd></>}
        </dl>
      </section>

      <Discussion c={c} token={token} onSaved={saved} />
    </div>
  );
}

export default function ReviewPortal() {
  const token = decodeURIComponent(window.location.hash.slice(1));
  const me = usePortal<any>(token ? "/review/me" : null, token, 300000);
  const list = usePortal<any>(token && me.data ? "/review/cases" : null, token);
  const [tab, setTab] = useState<"waiting" | "decided" | "all">("waiting");
  const [selected, setSelected] = useState<string | null>(null);
  useEffect(() => { document.title = "AI use case reviews"; }, []);

  const bar = (
    <header className="public-bar">
      <Brand sub="AI use case reviews" />
      <div className="spacer" />
      {me.data && <span className="portal-who"><span className="dot" /><span>{me.data.name}<span className="label-wide">, {me.data.team} team</span></span></span>}
    </header>
  );
  if (!token) {
    return <div className="public-page">{bar}<div className="public-wrap"><Invalid message="Open the personal review link you received from the AI governance team." /></div></div>;
  }
  if (me.error) {
    return <div className="public-page">{bar}<div className="public-wrap"><Invalid message={me.error.message} /></div></div>;
  }
  if (!me.data) return <div className="public-page">{bar}</div>;
  const team: string = me.data.team;
  const items: any[] = list.data?.items ?? [];
  const shown = items.filter((i) => tab === "all" ? true
    : tab === "waiting" ? i.my_status === "pending" && i.stage !== "retired" : i.my_status !== "pending");

  return (
    <div className="public-page">
      {bar}
      <div className="portal-wrap">
        <div className="portal-head">
          <h1 className="page-title">Reviews for the {team} team</h1>
          <p className="page-sub">
            Requests to use AI{me.data.company ? ` at ${me.data.company}` : ""}. Read each one and record the {team} decision.
            Decisions and comments are saved to the AI inventory straight away.
          </p>
        </div>
        <div className={`portal-grid ${selected ? "has-detail" : ""}`}>
          <aside className="portal-list">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <Segmented label="Requests" value={tab} onChange={setTab} options={[
                ["waiting", `Waiting (${list.data?.counts.waiting ?? 0})`], ["decided", "Decided"], ["all", "All"]]} />
              <button className="btn ghost icon" onClick={list.reload} aria-label="Refresh" title="Refresh"><RefreshCw size={15} /></button>
            </div>
            {list.error && <ErrorBox message={list.error.message} />}
            {list.data && shown.length === 0 && (
              <div className="portal-empty"><Inbox size={20} /><span>{tab === "waiting" ? `Nothing is waiting for the ${team} team.` : "No requests here."}</span></div>
            )}
            <div className="portal-items">
              {shown.map((i) => (
                <button key={i.id} className={`portal-item ${selected === i.id ? "active" : ""}`} onClick={() => setSelected(i.id)}>
                  <div className="row" style={{ justifyContent: "space-between", gap: 8 }}>
                    <span className="name">{i.name}</span>
                    <ReviewBadge status={i.my_status} short />
                  </div>
                  <div className="meta"><span className="mono">{i.ref}</span> · {i.department || i.owner_name || "No department"} · {ago(i.created_at)}</div>
                  {i.flags.length > 0 && <div className="flags">{i.flags.join(" · ")}</div>}
                </button>
              ))}
            </div>
          </aside>
          <section className="portal-detail">
            {selected
              ? <Detail key={selected} id={selected} team={team} token={token} onBack={() => setSelected(null)} onChanged={list.reload} />
              : <div className="portal-placeholder card"><Note>Choose a request on the left to read it and record the {team} decision.</Note></div>}
          </section>
        </div>
      </div>
    </div>
  );
}
