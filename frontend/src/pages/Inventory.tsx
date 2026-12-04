import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Download, ExternalLink, Eye, Link2, MessageSquareReply, Pencil, Plus, Search, TriangleAlert, UserRoundCheck } from "lucide-react";
import { api, query, useApi } from "../api";
import { useMe } from "../App";
import {
  AUDIENCE_LABEL, DATA_HELP, DECISION_LABEL, DecisionBadge, REVIEW_LABEL, RISK_LABEL, ReviewBadge, RiskLabel, STAGE_LABEL,
} from "../components/inventory";
import { Card, CopyField, Drawer, Empty, ErrorBox, Field, Meter, Note, PageHeader, Stat } from "../components/ui";
import { ago, co2, dateTime, fullDateTime, kwh, num, pct } from "../format";

const EMPTY = {
  name: "", purpose: "", owner_name: "", owner_email: "", department: "", stage: "proposed", risk_class: "unassessed",
  ai_system: "", vendor: "", app_id: "", audience: "internal", data_categories: [] as string[], pii_details: "",
  automated_decisions: false, expected_users: "", human_oversight: "",
};

function UseCaseForm({ initial, meta, onClose, onSaved }: { initial: any; meta: any; onClose: () => void; onSaved: (id: string) => void }) {
  const editing = Boolean(initial?.id);
  const [form, setForm] = useState<any>(() => ({ ...EMPTY, ...(initial ?? {}), app_id: initial?.app_id ?? "" }));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const apps = useApi<any>("/meta");
  const set = (patch: any) => setForm({ ...form, ...patch });
  const toggle = (cat: string) => set({
    data_categories: form.data_categories.includes(cat) ? form.data_categories.filter((c: string) => c !== cat) : [...form.data_categories, cat],
  });
  const save = async () => {
    setBusy(true);
    setError(null);
    const body: any = {};
    for (const key of Object.keys(EMPTY)) body[key] = form[key];
    body.app_id = form.app_id || null;
    try {
      const result = editing
        ? await api<any>(`/inventory/${initial.id}`, { method: "PATCH", body })
        : await api<any>("/inventory", { body });
      onSaved(result.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer title={editing ? `Edit ${initial.ref}` : "Register an AI use case"} sub={editing ? initial.name : "Each review team is asked to review it"} onClose={onClose}>
      <div className="stack">
        <Field label="Name"><input className="input" value={form.name} onChange={(e) => set({ name: e.target.value })} autoFocus /></Field>
        <Field label="Purpose" hint="What the AI does and the business reason for it.">
          <textarea className="textarea" rows={3} value={form.purpose} onChange={(e) => set({ purpose: e.target.value })} />
        </Field>
        <div className="form-grid">
          <Field label="Business owner"><input className="input" value={form.owner_name} onChange={(e) => set({ owner_name: e.target.value })} /></Field>
          <Field label="Owner email"><input className="input" type="email" value={form.owner_email} onChange={(e) => set({ owner_email: e.target.value })} /></Field>
          <Field label="Department"><input className="input" value={form.department} onChange={(e) => set({ department: e.target.value })} /></Field>
          <Field label="Expected users"><input className="input" value={form.expected_users} onChange={(e) => set({ expected_users: e.target.value })} placeholder="For example 20 agents" /></Field>
          <Field label="AI system or model"><input className="input" value={form.ai_system} onChange={(e) => set({ ai_system: e.target.value })} /></Field>
          <Field label="Vendor"><input className="input" value={form.vendor} onChange={(e) => set({ vendor: e.target.value })} /></Field>
          <Field label="Stage">
            <select className="select" value={form.stage} onChange={(e) => set({ stage: e.target.value })}>
              {Object.entries(STAGE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Risk class" hint="EU AI Act classification, once assessed.">
            <select className="select" value={form.risk_class} onChange={(e) => set({ risk_class: e.target.value })}>
              {Object.entries(RISK_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Used by or shown to">
            <select className="select" value={form.audience} onChange={(e) => set({ audience: e.target.value })}>
              {Object.entries(AUDIENCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Linked tool" hint="Connects the use case to its live usage.">
            <select className="select" value={form.app_id} onChange={(e) => set({ app_id: e.target.value })}>
              <option value="">Not linked</option>
              {(apps.data?.apps ?? []).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </Field>
        </div>
        <div className="field">
          <span className="label">Data used</span>
          <div className="choices cols">
            {Object.entries(meta.data_categories as Record<string, string>).map(([key, label]) => (
              <label key={key} className={`choice ${form.data_categories.includes(key) ? "checked" : ""}`}>
                <input type="checkbox" checked={form.data_categories.includes(key)} onChange={() => toggle(key)} />
                <span>{label}<span className="hint">{DATA_HELP[key]}</span></span>
              </label>
            ))}
          </div>
        </div>
        <Field label="Personal data details"><textarea className="textarea" rows={2} value={form.pii_details} onChange={(e) => set({ pii_details: e.target.value })} /></Field>
        <label className="row" style={{ fontSize: 13.5 }}>
          <input type="checkbox" checked={form.automated_decisions} onChange={(e) => set({ automated_decisions: e.target.checked })} />
          Makes or supports decisions about people (hiring, performance, credit, access to services)
        </label>
        <Field label="Human oversight"><textarea className="textarea" rows={2} value={form.human_oversight} onChange={(e) => set({ human_oversight: e.target.value })} /></Field>
        <ErrorBox message={error} />
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" onClick={save} disabled={busy || form.name.trim().length < 3}>{editing ? "Save changes" : "Register and request review"}</button>
        </div>
      </div>
    </Drawer>
  );
}

function ReviewCard({ review, useCaseId, canEdit, onSaved }: { review: any; useCaseId: string; canEdit: boolean; onSaved: (d: any) => void }) {
  const [status, setStatus] = useState(review.status);
  const [note, setNote] = useState("");
  const [share, setShare] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setStatus(review.status), [review.status]);
  useEffect(() => setShare(status === "changes_requested" || status === "rejected"), [status]);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api(`/inventory/${useCaseId}/reviews/${encodeURIComponent(review.team)}`, { body: { status, note, share_note: share } }));
      setNote("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="review-card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="team">{review.team}</span>
        <ReviewBadge status={review.status} />
      </div>
      {review.reviewer && <div className="muted" style={{ fontSize: 12 }}>{review.reviewer}, {dateTime(review.decided_at)}</div>}
      {review.note && <div className="secondary" style={{ fontSize: 13 }}>{review.note}</div>}
      {review.note && review.note_shared && <span className="tag-shared"><Eye size={12} />Shared with the requester</span>}
      {canEdit && (
        <div className="stack-sm" style={{ marginTop: 4 }}>
          <select className="select" value={status} onChange={(e) => setStatus(e.target.value)} aria-label={`${review.team} decision`}>
            {Object.entries(REVIEW_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <textarea className="textarea" rows={2} value={note} onChange={(e) => setNote(e.target.value)}
            placeholder={status === "changes_requested" || status === "rejected" ? "Required: what must change, or why" : "Note (optional)"} />
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
            <label className="share-toggle"><input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} />Share note with the requester</label>
            <button className="btn sm primary" onClick={save} disabled={busy || (status === review.status && !note.trim())}>Save decision</button>
          </div>
          <ErrorBox message={error} />
        </div>
      )}
    </div>
  );
}

function UseCaseDetail({ id, meta, onChanged, onEdit }: { id: string; meta: any; onChanged: () => void; onEdit: (uc: any) => void }) {
  const me = useMe();
  const canEdit = me.role !== "auditor";
  const { data, error } = useApi<any>(`/inventory/${id}`, 20000);   // decisions from the review portal appear without reloading
  const [uc, setUc] = useState<any>(null);
  const [comment, setComment] = useState("");
  const [team, setTeam] = useState("");
  const [shareComment, setShareComment] = useState(false);
  const [requesterLink, setRequesterLink] = useState<string | null>(null);
  useEffect(() => { if (data) setUc(data); }, [data]);
  if (error && !uc) return <ErrorBox message={error} />;
  if (!uc) return null;
  const updated = (d: any) => { setUc(d); onChanged(); };
  const post = async () => {
    updated(await api(`/inventory/${id}/comments`, { body: { text: comment, team: team || null, share: shareComment } }));
    setComment("");
    setShareComment(false);
  };
  const showLink = async () => setRequesterLink((await api<any>(`/inventory/${id}/requester-link`)).link);
  const u = uc.usage;
  return (
    <div>
      <div className="row-wrap" style={{ marginBottom: 12 }}>
        <DecisionBadge decision={uc.decision} />
        <span className="chip">{STAGE_LABEL[uc.stage]}</span>
        {["high", "prohibited"].includes(uc.risk_class) ? <RiskLabel risk={uc.risk_class} />
          : <span className="chip">Risk: {RISK_LABEL[uc.risk_class]}</span>}
        {uc.source === "request_form" && <span className="chip">Request form</span>}
        {canEdit && (
          <span className="row" style={{ marginLeft: "auto", gap: 6 }}>
            {uc.owner_email && <button className="btn sm" onClick={showLink} title="The private link where the requester follows the review"><Link2 size={13} />Requester link</button>}
            <button className="btn sm" onClick={() => onEdit(uc)}><Pencil size={13} />Edit</button>
          </span>
        )}
      </div>
      {requesterLink && (
        <div className="stack-sm" style={{ marginBottom: 12 }}>
          <CopyField value={requesterLink} label="Requester link" />
          <span className="hint">Send this to {uc.owner_name || uc.owner_email}. It shows the request, each team's status and the notes and comments you share, and lets them reply.</span>
        </div>
      )}
      <p style={{ fontSize: 14 }}>{uc.purpose || <span className="muted">No purpose described.</span>}</p>

      <div className="section-title">Reviews</div>
      <div className="review-grid">
        {uc.reviews.map((r: any) => <ReviewCard key={r.team} review={r} useCaseId={uc.id} canEdit={canEdit} onSaved={updated} />)}
      </div>

      {uc.app && (
        <>
          <div className="section-title">Live usage, last 30 days</div>
          {u && u.interactions > 0 ? (
            <dl className="kv">
              <dt>Tool</dt><dd>{uc.app.name} ({uc.app.kind === "gateway" ? "governed by the gateway" : "observed"})</dd>
              <dt>Interactions</dt><dd className="num">{num(u.interactions)} by {u.users} {u.users === 1 ? "person" : "people"}</dd>
              <dt>Sensitive content</dt><dd className="num">{pct(u.flag_rate)} of interactions ({u.flagged}), {u.blocked} blocked</dd>
              <dt>Open alerts</dt><dd className="num">{u.open_alerts}</dd>
              <dt>Last used</dt><dd>{ago(u.last)}</dd>
              {u.impact && (
                <>
                  <dt>CO₂e, location-based</dt>
                  <dd className="num">
                    {u.impact.with_figures > 0 ? co2(u.impact.co2e_kg) : "Can't be estimated"}
                    {u.impact.with_figures > 0 && <span className="muted">, {kwh(u.impact.energy_kwh)}</span>}
                    {" "}<Link to={`/activity?range=30d&app_id=${uc.app.id}&impact_method=any`}>Requests</Link>
                    {" · "}<Link to="/sustainability?by=use_case&range=30d">Sustainability</Link>
                  </dd>
                </>
              )}
            </dl>
          ) : <Note>{uc.app.name} is linked but has no recorded interactions in the last 30 days.</Note>}
        </>
      )}

      <div className="section-title">Details</div>
      <dl className="kv">
        <dt>Reference</dt><dd className="mono">{uc.ref}</dd>
        <dt>Business owner</dt><dd>{uc.owner_name || "Not set"}{uc.owner_email && <span className="muted"> ({uc.owner_email})</span>}</dd>
        <dt>Department</dt><dd>{uc.department || "Not set"}</dd>
        <dt>AI system</dt><dd>{[uc.ai_system, uc.vendor].filter(Boolean).join(", ") || "Not set"}</dd>
        <dt>Used by or shown to</dt><dd>{AUDIENCE_LABEL[uc.audience]}{uc.expected_users && `, ${uc.expected_users}`}</dd>
        <dt>Data used</dt>
        <dd>{uc.data_categories.length ? <span className="chips">{uc.data_categories.map((c: string) => <span key={c} className="chip">{meta.data_categories[c]}</span>)}</span> : "Not specified"}</dd>
        <dt>Personal data details</dt><dd>{uc.pii_details || <span className="muted">None given</span>}</dd>
        <dt>Decisions about people</dt><dd>{uc.automated_decisions ? <span className="badge high">Yes</span> : "No"}</dd>
        <dt>Human oversight</dt><dd>{uc.human_oversight || <span className="muted">Not described</span>}</dd>
        <dt>Linked tool</dt><dd>{uc.app?.name ?? <span className="muted">Not linked</span>}</dd>
        <dt>Registered</dt><dd>{fullDateTime(uc.created_at)} by {uc.created_by}</dd>
      </dl>

      <div className="section-title">Discussion and history</div>
      <ul className="timeline">
        {uc.comments.map((c: any) => (
          <li key={c.id}>
            <span style={{ fontWeight: 500 }}>{c.author}</span>
            {c.team && <span className="chip" style={{ marginLeft: 6 }}>{c.team}</span>}
            {c.kind === "requester" && <span className="tag-requester" style={{ marginLeft: 6 }}><MessageSquareReply size={12} />Requester</span>}
            {c.kind !== "requester" && c.shared && <span className="tag-shared" style={{ marginLeft: 6 }}><Eye size={12} />Shared</span>}
            <span className="muted"> {fullDateTime(c.ts)}</span>
            <div className={c.kind === "comment" ? "" : "secondary"} style={{ whiteSpace: "pre-wrap" }}>{c.text}</div>
          </li>
        ))}
      </ul>
      {canEdit && (
        <div className="stack-sm">
          <textarea className="textarea" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment" />
          <div className="row" style={{ justifyContent: "flex-end", flexWrap: "wrap" }}>
            <label className="share-toggle" style={{ marginRight: "auto" }}><input type="checkbox" checked={shareComment} onChange={(e) => setShareComment(e.target.checked)} />Visible to the requester</label>
            <select className="select" value={team} onChange={(e) => setTeam(e.target.value)} aria-label="Comment on behalf of">
              <option value="">No team</option>
              {meta.teams.map((t: string) => <option key={t} value={t}>{t}</option>)}
            </select>
            <button className="btn" onClick={post} disabled={!comment.trim()}>Post comment</button>
          </div>
        </div>
      )}
    </div>
  );
}

function Reviewers({ teams, onClose }: { teams: string[]; onClose: () => void }) {
  const { data, error, reload } = useApi<any>("/reviewers");
  const [form, setForm] = useState({ name: "", email: "", team: teams[0] ?? "" });
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      await reload();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const add = () => run(async () => {
    await api("/reviewers", { body: form });
    setForm({ name: "", email: "", team: form.team });
  });
  const items: any[] = data?.items ?? [];
  return (
    <Drawer title="Reviewers" sub="People in the review teams who decide through a personal link, without a console account" onClose={onClose}>
      <div className="stack">
        <Note>
          A reviewer opens their link, sees the requests waiting for their team, and records the decision and comments.
          Everything appears here at once. {data?.email_enabled
            ? "The link is emailed to them when you add them."
            : "Email is not configured, so copy the link and send it to them yourself."} A new link replaces the old one.
        </Note>
        <ErrorBox message={error || actionError} />
        <Card title="Add a reviewer">
          <div className="form-grid">
            <Field label="Name"><input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="Work email"><input className="input" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
            <Field label="Review team">
              <select className="select" value={form.team} onChange={(e) => setForm({ ...form, team: e.target.value })}>
                {teams.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
          </div>
          <div className="row" style={{ justifyContent: "flex-end", marginTop: 12 }}>
            <button className="btn primary" onClick={add} disabled={busy || form.name.trim().length < 2 || !form.email.includes("@")}><Plus size={14} />Add reviewer</button>
          </div>
        </Card>
        {teams.map((t) => {
          const members = items.filter((r) => r.team === t);
          return (
            <Card key={t} title={t} sub={members.filter((r) => !r.revoked).length ? undefined : "No reviewer yet"}>
              {members.length === 0 ? <span className="muted" style={{ fontSize: 13 }}>Add someone from the {t} team above.</span> : members.map((r) => (
                <div className="reviewer-row" key={r.id}>
                  <div>
                    <div style={{ fontWeight: 500 }}>{r.name} {r.revoked && <span className="badge outline" style={{ marginLeft: 6 }}>Revoked</span>}</div>
                    <div className="muted" style={{ fontSize: 12.5 }}>{r.email} · {r.last_used_at ? `last opened ${ago(r.last_used_at)}` : "not opened yet"}</div>
                  </div>
                  <div className="actions">
                    <button className="btn sm" disabled={busy} onClick={() => run(() => api(`/reviewers/${r.id}/new-link`, { method: "POST" }))}>New link</button>
                    {!r.revoked && <button className="btn sm danger" disabled={busy} onClick={() => run(() => api(`/reviewers/${r.id}`, { method: "DELETE" }))}>Revoke</button>}
                  </div>
                  {r.link && <CopyField value={r.link} label={`Review link for ${r.name}`} />}
                </div>
              ))}
            </Card>
          );
        })}
      </div>
    </Drawer>
  );
}

export default function Inventory() {
  const me = useMe();
  const canEdit = me.role !== "auditor";
  const [params, setParams] = useSearchParams();
  const selected = params.get("id");
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [stage, setStage] = useState("");
  const [decision, setDecision] = useState("");
  const [risk, setRisk] = useState("");
  const [form, setForm] = useState<any | null>(null);
  const [reviewers, setReviewers] = useState(false);
  const [version, setVersion] = useState(0);
  const meta = useApi<any>("/inventory/meta");
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(q), 250);
    return () => window.clearTimeout(timer);
  }, [q]);
  const { data, error, loading, reload } = useApi<any>(`/inventory${query({ q: debounced, stage, decision_filter: decision, risk })}`, 30000);
  const open = (id: string | null) => {
    const copy = new URLSearchParams(params);
    if (id) copy.set("id", id); else copy.delete("id");
    setParams(copy, { replace: true });
  };
  if (error && !data) return <ErrorBox message={error} />;
  if (!data || !meta.data) return null;
  const s = data.summary;
  const teamList: string[] = data.teams;
  const current = data.items.find((i: any) => i.id === selected);

  return (
    <div className="stack">
      <PageHeader title="AI inventory" sub={`Every AI use case in the company, its review by ${teamList.join(", ")}, and how much it is actually used.`}>
        <a className="btn" href="/request" target="_blank" rel="noopener"><ExternalLink size={14} />Request form</a>
        {canEdit && <button className="btn" onClick={() => setReviewers(true)}><UserRoundCheck size={14} />Reviewers</button>}
        <a className="btn" href="/api/inventory/export" download><Download size={14} />Export</a>
        {canEdit && <button className="btn primary" onClick={() => setForm({})}><Plus size={15} />Register use case</button>}
      </PageHeader>

      <div className={`metrics ${loading ? "loading-fade" : ""}`}>
        <Stat label="Use cases" value={num(s.total)} foot={<span>{s.production} in production</span>} />
        <Stat label="New requests" value={num(s.new_requests)} foot={<span>Not reviewed yet</span>} />
        <Stat label="Being reviewed" value={num(s.awaiting)} />
        <Stat label="Changes requested" value={num(s.changes_requested)} />
        <Stat label="Approved" value={num(s.approved)} foot={<span>{s.rejected} rejected</span>} />
        <Stat label="High risk" value={num(s.high_risk)} foot={<span>High or prohibited class</span>} />
      </div>

      <div className="grid cols-2">
        <Card title="Review queue" sub="Use cases waiting for a decision from each team">
          <div className="team-queue">
            {teamList.map((t) => (
              <div className="q" key={t}>
                <div className="secondary" style={{ fontSize: 12.5 }}>{t}</div>
                <div className="n">{data.pending_by_team[t] ?? 0}</div>
                <div className="muted" style={{ fontSize: 12 }}>pending</div>
              </div>
            ))}
          </div>
        </Card>
        <Card title="AI in use without approval" sub="Tools with activity in the last 30 days and no approved use case" flush>
          {data.unapproved_tools.length === 0 ? <Empty title="Every tool in use has an approved use case" /> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Tool</th><th className="right">Interactions</th><th className="right">People</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {data.unapproved_tools.map((t: any) => (
                    <tr key={t.app.id}>
                      <td><span className="row" style={{ alignItems: "flex-start" }}><TriangleAlert size={14} style={{ color: "var(--serious)", flex: "none", marginTop: 3 }} />{t.app.name}</span></td>
                      <td className="right num">{num(t.interactions)}</td>
                      <td className="right num">{t.users}</td>
                      <td className="secondary">{t.use_case ? `${t.use_case.ref}: ${DECISION_LABEL[t.use_case.decision]}` : "Not registered"}</td>
                      <td className="right">
                        {t.use_case ? <button className="btn sm" onClick={() => open(t.use_case.id)}>Open</button>
                          : canEdit && <button className="btn sm" onClick={() => setForm({ name: t.app.name, app_id: t.app.id, stage: "production" })}>Register</button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <div>
        <div className="filters">
          <div className="search"><Search size={15} />
            <input className="input" placeholder="Search name, owner or vendor" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
          </div>
          <select className="select" value={decision} onChange={(e) => setDecision(e.target.value)} aria-label="Decision">
            <option value="">Any decision</option>
            {Object.entries(DECISION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select className="select" value={stage} onChange={(e) => setStage(e.target.value)} aria-label="Stage">
            <option value="">Any stage</option>
            {Object.entries(STAGE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select className="select" value={risk} onChange={(e) => setRisk(e.target.value)} aria-label="Risk class">
            <option value="">Any risk class</option>
            {Object.entries(RISK_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <span className="muted" style={{ marginLeft: "auto", fontSize: 13 }}>{data.items.length} use cases</span>
        </div>
        <Card flush>
          {data.items.length === 0 ? <Empty title="No use cases match" /> : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Use case</th><th>Risk</th>
                    {teamList.map((t) => <th key={t} className="team-col">{t}</th>)}
                    <th>Decision</th><th>Usage, 30 days</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((i: any) => (
                    <tr key={i.id} className={`clickable ${selected === i.id ? "selected" : ""}`} onClick={() => open(i.id)}
                      tabIndex={0} onKeyDown={(e) => e.key === "Enter" && open(i.id)}>
                      <td style={{ maxWidth: 280 }}>
                        <div style={{ fontWeight: 500 }}>{i.name}</div>
                        <div className="sub truncate" title={`${i.department}, ${i.owner_name}, updated ${ago(i.updated_at)}`}>
                          <span className="mono">{i.ref}</span>
                          {[STAGE_LABEL[i.stage], i.department || i.owner_name, i.source === "request_form" ? "request form" : ""]
                            .filter(Boolean).map((part) => ` · ${part}`).join("")}</div>
                      </td>
                      <td className="nowrap"><RiskLabel risk={i.risk_class} /></td>
                      {i.reviews.map((r: any) => <td key={r.team} className="team-col"><ReviewBadge status={r.status} short /></td>)}
                      <td><DecisionBadge decision={i.decision} /></td>
                      <td>
                        {i.usage ? (
                          <div style={{ minWidth: 110 }}>
                            <div className="num nowrap" style={{ fontSize: 12.5 }}>{num(i.usage.interactions)} by {i.usage.users}</div>
                            <Meter value={i.usage.flag_rate} max={15} />
                          </div>
                        ) : <span className="muted nowrap">Not linked</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      {selected && (
        <Drawer title={current?.name ?? "Use case"} sub={current?.ref} onClose={() => open(null)}>
          <UseCaseDetail key={`${selected}-${version}`} id={selected} meta={meta.data} onChanged={reload} onEdit={(uc) => setForm(uc)} />
        </Drawer>
      )}
      {reviewers && <Reviewers teams={teamList} onClose={() => setReviewers(false)} />}
      {form && (
        <UseCaseForm initial={form} meta={meta.data} onClose={() => setForm(null)}
          onSaved={(id) => { setForm(null); setVersion(version + 1); reload(); open(id); }} />
      )}
    </div>
  );
}
