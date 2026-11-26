import { FormEvent, ReactNode, useEffect, useState } from "react";
import { CircleCheck } from "lucide-react";
import { api } from "../api";
import { DATA_HELP, DecisionBadge, ReviewBadge, SENSITIVE } from "../components/inventory";
import { CopyField, ErrorBox, Field, Segmented } from "../components/ui";
import { Brand } from "../components/Logo";
import { fullDateTime } from "../format";

const INITIAL = {
  requester_name: "", requester_email: "", department: "", name: "", purpose: "", ai_system: "", vendor: "",
  usage: "idea", audience: "internal", expected_users: "", data_categories: [] as string[], pii_details: "",
  automated_decisions: false, oversight: "always", notes: "", website: "",
};

function Choice(props: { type: "radio" | "checkbox"; name: string; checked: boolean; onChange: () => void; label: string; hint?: string }) {
  return (
    <label className={`choice ${props.checked ? "checked" : ""}`}>
      <input type={props.type} name={props.name} checked={props.checked} onChange={props.onChange} />
      <span>{props.label}{props.hint && <span className="hint">{props.hint}</span>}</span>
    </label>
  );
}

function Section({ title, lead, step, children }: { title: string; lead?: string; step?: number; children: ReactNode }) {
  return (
    <section className="form-section">
      <span className="step" aria-hidden>{step ?? ""}</span>
      <div className="content">
        <h2>{title}</h2>
        {lead && <p className="lead">{lead}</p>}
        {children}
      </div>
    </section>
  );
}

function Required() {
  return <span className="req" aria-hidden>*</span>;
}

function NewRequest({ config }: { config: any }) {
  const [form, setForm] = useState({ ...INITIAL });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<any>(null);
  const set = (patch: Partial<typeof INITIAL>) => setForm({ ...form, ...patch });
  const toggle = (cat: string) => set({
    data_categories: form.data_categories.includes(cat) ? form.data_categories.filter((c) => c !== cat) : [...form.data_categories, cat],
  });
  const needsDetails = form.data_categories.some((c) => SENSITIVE.includes(c));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setDone(await api("/intake", { body: form }));
      window.scrollTo(0, 0);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div className="card" style={{ padding: 24 }}>
        <div className="row" style={{ gap: 10, marginBottom: 8 }}>
          <CircleCheck size={22} style={{ color: "var(--good)" }} />
          <h2 style={{ fontSize: 17, fontWeight: 600 }}>Request {done.ref} submitted</h2>
        </div>
        <p className="secondary">"{done.name}" has been added to the AI inventory and sent for review to {done.teams.join(", ")}.</p>
        <div className="divider" />
        <p style={{ fontWeight: 600, marginBottom: 6 }}>What happens next</p>
        <ol className="secondary" style={{ margin: 0, paddingLeft: 20, lineHeight: 1.8 }}>
          <li>Each team reviews the request and may ask questions.</li>
          <li>Your private page shows each team's status, their notes for you, and lets you reply.</li>
          <li>Do not use the tool with company or personal data until the request is approved.</li>
        </ol>
        <div className="divider" />
        <p style={{ fontWeight: 600, marginBottom: 6 }}>Your private link</p>
        <CopyField value={done.link} label="Your private link" />
        <p className="hint" style={{ marginTop: 6 }}>
          Bookmark it{done.emailed ? ". We also emailed it to you" : ""}. Anyone with the link can see the request, so keep it to yourself.
          Your reference is <strong className="mono">{done.ref}</strong>.
        </p>
        <div className="row" style={{ marginTop: 16, flexWrap: "wrap" }}>
          <a className="btn primary" href={new URL(done.link).pathname + new URL(done.link).hash}>Open my request page</a>
          <button className="btn" onClick={() => { setDone(null); setForm({ ...INITIAL }); }}>Submit another request</button>
        </div>
      </div>
    );
  }

  return (
    <form className="card" onSubmit={submit}>
      <Section step={1} title="About you">
        <div className="form-grid">
          <Field label={<>Your name<Required /></>}><input className="input" required value={form.requester_name} onChange={(e) => set({ requester_name: e.target.value })} autoComplete="name" /></Field>
          <Field label={<>Work email<Required /></>}><input className="input" type="email" required value={form.requester_email} onChange={(e) => set({ requester_email: e.target.value })} autoComplete="email" /></Field>
          <Field label="Department"><input className="input" value={form.department} onChange={(e) => set({ department: e.target.value })} /></Field>
        </div>
      </Section>

      <Section step={2} title="The AI tool" lead="Describe the tool and what you want to do with it.">
        <Field label={<>Name of the tool or project<Required /></>}><input className="input" required minLength={3} value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="For example: Summaries of customer calls" /></Field>
        <Field label={<>What will you use it for?<Required /></>} hint="The task, who benefits, and why AI is needed.">
          <textarea className="textarea" required minLength={10} rows={4} value={form.purpose} onChange={(e) => set({ purpose: e.target.value })} />
        </Field>
        <div className="form-grid">
          <Field label="AI product or model" hint="For example ChatGPT, Microsoft Copilot, an internal tool."><input className="input" value={form.ai_system} onChange={(e) => set({ ai_system: e.target.value })} /></Field>
          <Field label="Vendor" hint="The company that provides it, if known."><input className="input" value={form.vendor} onChange={(e) => set({ vendor: e.target.value })} /></Field>
        </div>
        <div className="field">
          <span className="label">Is it already in use?<Required /></span>
          <div className="choices">
            <Choice type="radio" name="usage" checked={form.usage === "idea"} onChange={() => set({ usage: "idea" })} label="No, this is a new idea" />
            <Choice type="radio" name="usage" checked={form.usage === "trying"} onChange={() => set({ usage: "trying" })} label="We are trying it out" />
            <Choice type="radio" name="usage" checked={form.usage === "regular"} onChange={() => set({ usage: "regular" })} label="Yes, it is already used regularly" />
          </div>
        </div>
        <div className="form-grid">
          <div className="field">
            <span className="label">Who will use it or see its results?<Required /></span>
            <div className="choices">
              {Object.entries(config.audiences as Record<string, string>).map(([key, label]) => (
                <Choice key={key} type="radio" name="audience" checked={form.audience === key} onChange={() => set({ audience: key })} label={label} />
              ))}
            </div>
          </div>
          <Field label="How many people will use it?"><input className="input" value={form.expected_users} onChange={(e) => set({ expected_users: e.target.value })} placeholder="For example 15" /></Field>
        </div>
      </Section>

      <Section step={3} title="Data" lead="Select everything that could be typed, pasted or uploaded into the tool.">
        <div className="choices cols">
          {Object.entries(config.data_categories as Record<string, string>).map(([key, label]) => (
            <Choice key={key} type="checkbox" name="data" checked={form.data_categories.includes(key)} onChange={() => toggle(key)} label={label} hint={DATA_HELP[key]} />
          ))}
        </div>
        {needsDetails && (
          <Field label={<>Which personal or sensitive data exactly?<Required /></>} hint="For example: customer names and phone numbers from call recordings.">
            <textarea className="textarea" required rows={3} value={form.pii_details} onChange={(e) => set({ pii_details: e.target.value })} />
          </Field>
        )}
        <div className="field">
          <span className="label">Will it make or support decisions about people?<Required /></span>
          <span className="hint">For example hiring, performance reviews, credit, prices for individuals or access to services.</span>
          <div className="choices">
            <Choice type="radio" name="decisions" checked={!form.automated_decisions} onChange={() => set({ automated_decisions: false })} label="No" />
            <Choice type="radio" name="decisions" checked={form.automated_decisions} onChange={() => set({ automated_decisions: true })} label="Yes" />
          </div>
        </div>
        <div className="field">
          <span className="label">Will a person check the AI output before it is used?<Required /></span>
          <div className="choices">
            <Choice type="radio" name="oversight" checked={form.oversight === "always"} onChange={() => set({ oversight: "always" })} label="Yes, always" />
            <Choice type="radio" name="oversight" checked={form.oversight === "sometimes"} onChange={() => set({ oversight: "sometimes" })} label="Sometimes" />
            <Choice type="radio" name="oversight" checked={form.oversight === "never"} onChange={() => set({ oversight: "never" })} label="No, the output is used directly" />
          </div>
        </div>
      </Section>

      <Section step={4} title="Anything else?">
        <Field label="Additional information" hint="Links, costs, deadlines, or anything the reviewers should know.">
          <textarea className="textarea" rows={3} value={form.notes} onChange={(e) => set({ notes: e.target.value })} />
        </Field>
        <div className="honeypot" aria-hidden>
          <label>Website<input tabIndex={-1} autoComplete="off" value={form.website} onChange={(e) => set({ website: e.target.value })} /></label>
        </div>
        <ErrorBox message={error} />
        <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
          <span className="hint">Your request is reviewed by {config.teams.join(", ")}.</span>
          <button className="btn primary" disabled={busy} style={{ height: 36 }}>{busy ? "Submitting" : "Submit request"}</button>
        </div>
      </Section>
    </form>
  );
}

function CheckStatus() {
  const [ref, setRef] = useState("");
  const [email, setEmail] = useState("");
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const lookup = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setResult(null);
    try {
      setResult(await api(`/intake/status?ref=${encodeURIComponent(ref)}&email=${encodeURIComponent(email)}`));
    } catch (err) {
      setError((err as Error).message);
    }
  };
  return (
    <div className="stack">
      <form className="card" onSubmit={lookup}>
        <Section step={1} title="Check the status of a request">
          <div className="form-grid">
            <Field label="Reference"><input className="input mono" required value={ref} onChange={(e) => setRef(e.target.value)} placeholder="AI-0012" /></Field>
            <Field label="Your work email"><input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          </div>
          <ErrorBox message={error} />
          <div><button className="btn primary">Check status</button></div>
        </Section>
      </form>
      {result && (
        <div className="card" style={{ padding: 20 }}>
          <div className="row-wrap" style={{ justifyContent: "space-between", marginBottom: 6 }}>
            <div>
              <div style={{ fontWeight: 600, fontSize: 15 }}>{result.name}</div>
              <div className="muted" style={{ fontSize: 12.5 }}><span className="mono">{result.ref}</span>, submitted {fullDateTime(result.submitted_at)}</div>
            </div>
            <DecisionBadge decision={result.decision} />
          </div>
          <div className="table-wrap" style={{ marginTop: 10 }}>
            <table className="table">
              <thead><tr><th>Team</th><th>Status</th><th>Message for you</th></tr></thead>
              <tbody>
                {result.reviews.map((r: any) => (
                  <tr key={r.team}>
                    <td style={{ fontWeight: 500 }}>{r.team}</td>
                    <td><ReviewBadge status={r.status} /></td>
                    <td className="secondary">{r.note || ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export default function RequestForm() {
  const [tab, setTab] = useState<"new" | "status">("new");
  const [config, setConfig] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    document.title = "AI tool request";
    api("/intake/config").then(setConfig).catch((e) => setError((e as Error).message));
  }, []);
  return (
    <div className="public-page">
      <header className="public-bar">
        <Brand sub={`AI tool requests${config?.company ? `, ${config.company}` : ""}`} />
      </header>
      <div className="public-wrap stack">
        <div className="public-head">
          <div className="grow">
            <h1 className="page-title">Request an AI tool</h1>
            <p className="page-sub">
              Tell us about an AI tool or use case you want to use{config?.company ? ` at ${config.company}` : ""}. It is added to the
              AI inventory and reviewed before it is used with company data.
            </p>
          </div>
        </div>
        <Segmented label="Form" value={tab} options={[["new", "New request"], ["status", "Check status"]]} onChange={setTab} />
        <ErrorBox message={error} />
        {config && (tab === "new" ? <NewRequest config={config} /> : <CheckStatus />)}
      </div>
    </div>
  );
}
