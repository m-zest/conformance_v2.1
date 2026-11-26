import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, CircleX, Clock, RotateCcw } from "lucide-react";
import { api } from "../api";
import { Brand } from "../components/Logo";
import { DecisionBadge, ReviewBadge } from "../components/inventory";
import { ErrorBox } from "../components/ui";
import { fullDateTime } from "../format";

const NEXT: Record<string, [typeof Clock, string, string]> = {
  awaiting_review: [Clock, "Waiting for review", "The teams have not started yet. You do not need to do anything. Do not use the tool with company or personal data until it is approved."],
  in_review: [Clock, "Being reviewed", "Some teams have decided, others are still reviewing. Do not use the tool with company or personal data until it is approved."],
  changes_requested: [RotateCcw, "Changes requested", "At least one team needs something to change. Read their notes below, make the changes, and reply to let them know."],
  approved: [CircleCheck, "Approved", "All teams have agreed. You can use the tool as described in your request. Ask again before using it for something else."],
  rejected: [CircleX, "Rejected", "The request cannot go ahead as described. The notes below explain why. Reply if you have questions."],
};

export default function RequestTrack() {
  const token = decodeURIComponent(window.location.hash.slice(1));
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [replyError, setReplyError] = useState<string | null>(null);
  useEffect(() => {
    document.title = "Your AI request";
    if (!token) return;
    const load = () => api("/intake/track", { token }).then((d) => { setData(d); setError(null); }).catch((e) => setError((e as Error).message));
    load();
    const timer = window.setInterval(() => document.visibilityState === "visible" && load(), 60000);
    return () => window.clearInterval(timer);
  }, [token]);
  const send = async () => {
    setBusy(true);
    setReplyError(null);
    try {
      setData(await api("/intake/track/reply", { token, body: { text: reply } }));
      setReply("");
    } catch (e) {
      setReplyError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const bar = <header className="public-bar"><Brand sub="AI tool requests" /></header>;
  if (!token || (error && !data)) {
    return (
      <div className="public-page">{bar}
        <div className="public-wrap">
          <div className="portal-invalid card"><CircleAlert size={22} />
            <div><h2>This link cannot be used</h2><p className="secondary">{error ?? "Open the private link from your request confirmation."}</p>
              <p className="secondary" style={{ marginTop: 8 }}>You can still <a href="/request">check the status with your reference and email</a>.</p></div>
          </div>
        </div>
      </div>
    );
  }
  if (!data) return <div className="public-page">{bar}</div>;
  const [Icon, headline, explain] = NEXT[data.decision] ?? NEXT.in_review;
  const decided = data.reviews.filter((r: any) => r.status !== "pending").length;
  const d = data.details;

  return (
    <div className="public-page">
      {bar}
      <div className="public-wrap stack">
        <div className="public-head">
          <div className="muted" style={{ fontSize: 12.5 }}><span className="mono">{data.ref}</span> · submitted {fullDateTime(data.submitted_at)}</div>
          <h1 className="page-title" style={{ marginTop: 4 }}>{data.name}</h1>
        </div>

        <section className={`card track-status ${data.decision}`}>
          <Icon size={22} />
          <div className="grow">
            <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
              <h2>{headline}</h2>
              <span className="muted" style={{ fontSize: 12.5 }}>{decided} of {data.reviews.length} teams have decided</span>
            </div>
            <p className="secondary">{explain}</p>
          </div>
        </section>

        <section className="card portal-section">
          <h3>Each team's review</h3>
          <div className="portal-teams">
            {data.reviews.map((r: any) => (
              <div key={r.team} className="portal-team">
                <div className="row" style={{ justifyContent: "space-between" }}><strong>{r.team}</strong><ReviewBadge status={r.status} short /></div>
                {r.decided_at && <div className="muted" style={{ fontSize: 12 }}>{fullDateTime(r.decided_at)}</div>}
                {r.note && <div style={{ fontSize: 13 }}>{r.note}</div>}
              </div>
            ))}
          </div>
        </section>

        <section className="card portal-section">
          <h3>Messages</h3>
          {data.updates.length === 0 ? <p className="muted" style={{ fontSize: 13 }}>No messages yet.</p> : (
            <ul className="timeline">
              {data.updates.map((u: any, i: number) => (
                <li key={i}>
                  <span style={{ fontWeight: 500 }}>{u.who}</span>
                  <span className="muted"> {fullDateTime(u.ts)}</span>
                  <div className={u.kind === "decision" ? "secondary" : ""} style={{ whiteSpace: "pre-wrap" }}>{u.text}</div>
                </li>
              ))}
            </ul>
          )}
          <div className="stack-sm" style={{ marginTop: 8 }}>
            <label className="field"><span className="label">Reply to the review teams</span>
              <textarea className="textarea" rows={3} value={reply} onChange={(e) => setReply(e.target.value)}
                placeholder="For example: what you changed, or an answer to a question" />
            </label>
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <button className="btn primary" onClick={send} disabled={busy || reply.trim().length < 2}>{busy ? "Sending" : "Send reply"}</button>
            </div>
            <ErrorBox message={replyError} />
          </div>
        </section>

        <section className="card portal-section">
          <div className="row" style={{ justifyContent: "space-between" }}><h3>What you submitted</h3><DecisionBadge decision={data.decision} /></div>
          <dl className="kv">
            <dt>Requested by</dt><dd>{d.requester} ({d.email}){d.department && `, ${d.department}`}</dd>
            <dt>What it is for</dt><dd style={{ whiteSpace: "pre-wrap" }}>{d.purpose}</dd>
            <dt>AI system</dt><dd>{[d.ai_system, d.vendor].filter(Boolean).join(", ") || <span className="muted">Not given</span>}</dd>
            <dt>How far along</dt><dd>{d.stage}</dd>
            <dt>Used by or shown to</dt><dd>{d.audience}{d.expected_users && `, about ${d.expected_users} people`}</dd>
            <dt>Data it will use</dt><dd>{d.data_categories.length ? <span className="chips">{d.data_categories.map((c: string) => <span key={c} className="chip">{c}</span>)}</span> : <span className="muted">Not given</span>}</dd>
            <dt>Personal data details</dt><dd>{d.pii_details || <span className="muted">None given</span>}</dd>
            <dt>Decisions about people</dt><dd>{d.automated_decisions ? "Yes" : "No"}</dd>
            <dt>Human oversight</dt><dd>{d.human_oversight || <span className="muted">Not described</span>}</dd>
          </dl>
        </section>
        <p className="muted" style={{ fontSize: 12.5 }}>Keep this link to yourself. Anyone with it can see this request and reply.</p>
      </div>
    </div>
  );
}
