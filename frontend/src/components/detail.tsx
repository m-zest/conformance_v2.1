import { Fragment, ReactNode } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, FileCheck2, ShieldCheck } from "lucide-react";
import { useApi } from "../api";
import { co2, fullDateTime, kwh, litres, money, ms, num, titleCase } from "../format";
import { ActionBadge, Drawer, Empty, ErrorBox, MethodBadge, ModeBadge, Note, SeverityBadge, SourceLabel, UserCell } from "./ui";

/** Renders stored text and highlights the placeholders that replaced sensitive values. */
export function RedactedText({ text }: { text: string | null | undefined }) {
  if (!text) return <div className="codeblock muted">Content is not stored for this interaction.</div>;
  const parts = text.split(/(\[[A-Z][A-Z0-9_]*_\d+\])/g);
  return (
    <div className="codeblock">
      {parts.map((part, i) => (/^\[[A-Z][A-Z0-9_]*_\d+\]$/.test(part) ? <mark key={i}>{part}</mark> : <Fragment key={i}>{part}</Fragment>))}
    </div>
  );
}

const ACTION_TEXT: Record<string, string> = { log: "Logged", mask: "Masked", block: "Blocked", allow: "Ignored" };

export function FindingsTable({ findings }: { findings: any[] }) {
  if (!findings?.length) return <Empty title="No sensitive content detected" />;
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr><th>Item</th><th>Category</th><th>Severity</th><th>Rule action</th><th>Detector</th><th className="right">Confidence</th></tr>
        </thead>
        <tbody>
          {findings.map((f) => (
            <tr key={f.id ?? `${f.entity_type}-${f.start}`}>
              <td>
                <div style={{ fontWeight: 500 }}>{titleCase(f.entity_label)}</div>
                <div className="sub">
                  {f.preview && <span className="mono">{f.preview}</span>}
                  {f.direction === "response" && <span> in the model response</span>}
                  {f.is_new === false && <span> (seen before from this user)</span>}
                </div>
              </td>
              <td className="secondary">{f.category_label}</td>
              <td><SeverityBadge level={f.severity} /></td>
              <td>{ACTION_TEXT[f.action] ?? f.action}</td>
              <td className="secondary">{f.detector}</td>
              <td className="right num">{Math.round(f.confidence * 100)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function outcomeNote(r: any): ReactNode {
  if (r.action === "blocked") return <Note tone="warn">The request was blocked and never reached the model provider.</Note>;
  if (r.action === "masked") return <Note tone="accent">Sensitive values were replaced with placeholders before the request was forwarded.</Note>;
  if (r.action === "observed") return <Note>This interaction was read from vendor logs after it happened. It could not be modified or blocked.</Note>;
  if (r.would_action) return <Note>The policy is in monitor mode, so the request was forwarded unchanged. In enforce mode it would have been {r.would_action === "block" ? "blocked" : "masked"}.</Note>;
  return null;
}

const IMPACT_NOTES: Record<string, string> = {
  "embodied-not-included": "Hardware manufacturing not included",
  "model-arch-not-released": "Model size not published: wider range",
  "model-arch-multimodal": "Multimodal model: lower precision",
  "country-not-configured": "Country not configured: EU-27 average",
  "measurement-pending": "Waiting for the GPU power reading",
  "local-estimated-without-power-reading": "No GPU power reading: estimated",
  "electricity-mix-wue-world": "World average used for the water factor",
  "electricity-mix-adpe-world": "World average used for resource depletion",
  "electricity-mix-pe-world": "World average used for primary energy",
  "region-unknown": "Region not in the region table",
};

function ImpactSection({ impact: i }: { impact: any }) {
  const range = (min: number | null, max: number | null) => (min == null ? null : { min, max: max ?? min });
  return (
    <>
      <div className="section-title">Energy and emissions</div>
      <dl className="kv">
        <dt>Method</dt><dd className="row-wrap"><MethodBadge method={i.method} /><span className="muted" style={{ fontSize: 12.5 }}>{i.method_detail || i.reason}</span></dd>
        {i.method !== "not_estimable" && (
          <>
            <dt>CO₂e, location-based</dt><dd className="num">{co2(range(i.gwp_kg_min, i.gwp_kg_max))}
              {i.gwp_embodied_kg_max != null && <span className="muted"> ({co2(range(i.gwp_usage_kg_min, i.gwp_usage_kg_max))} electricity, {co2(range(i.gwp_embodied_kg_min, i.gwp_embodied_kg_max))} hardware)</span>}</dd>
            <dt>Energy</dt><dd className="num">{kwh(range(i.energy_kwh_min, i.energy_kwh_max))}</dd>
            {i.water_l_max != null && <><dt>Water</dt><dd className="num">{litres(range(i.water_l_min, i.water_l_max))}</dd></>}
            <dt>Grid factor</dt><dd>{Math.round(i.grid_gco2e_per_kwh)} g CO₂e/kWh, {i.grid_note}<div className="sub muted">{i.grid_source}</div></dd>
          </>
        )}
        <dt>Where it ran</dt><dd>{i.zone_note || "Unknown"}</dd>
        <dt>Method details</dt><dd><Link to="/sustainability/method">How the figures are made</Link></dd>
        {i.size_source && <><dt>Model size</dt><dd><a href={i.size_source} target="_blank" rel="noopener">{i.size_source.replace("https://", "")}</a></dd></>}
        {i.warnings?.length > 0 && <><dt>Notes</dt><dd className="chips">{i.warnings.map((w: string) => <span key={w} className="chip" title={w}>{IMPACT_NOTES[w] ?? w}</span>)}</dd></>}
      </dl>
    </>
  );
}

export function RequestDetail({ id }: { id: string }) {
  const { data: r, error } = useApi<any>(`/activity/${id}`);
  if (error) return <ErrorBox message={error} />;
  if (!r) return null;
  return (
    <div>
      <div className="row-wrap" style={{ marginBottom: 14 }}>
        <ActionBadge action={r.action} would={r.would_action} />
        {r.finding_count > 0 && <SeverityBadge level={r.severity} />}
        <SourceLabel source={r.source} />
        <span className="muted" style={{ fontSize: 12.5 }}>{fullDateTime(r.ts)}</span>
      </div>
      {outcomeNote(r)}

      <div className="section-title">Context</div>
      <dl className="kv">
        <dt>User</dt><dd><UserCell user={r.user} /></dd>
        <dt>Tool</dt><dd>{r.app?.name ?? "Unknown"}{r.host_app ? `, ${r.host_app}` : ""}</dd>
        {r.model && <><dt>Model</dt><dd className="mono">{r.model}</dd></>}
        <dt>Policy mode</dt><dd><ModeBadge mode={r.source === "gateway" ? r.mode : null} /></dd>
        {r.source === "gateway" && r.action !== "blocked" && (
          <>
            <dt>Tokens</dt><dd className="num">{num(r.input_tokens)} in, {num(r.output_tokens)} out{r.usage_estimated ? " (estimated)" : ""}</dd>
            <dt>Estimated cost</dt><dd className="num">{money(r.cost_usd)}</dd>
            <dt>Latency</dt><dd className="num">{ms(r.latency_ms)} total, {ms(r.overhead_ms)} added by the gateway</dd>
          </>
        )}
        {r.error && <><dt>Note</dt><dd>{r.error}</dd></>}
      </dl>

      {r.impact && <ImpactSection impact={r.impact} />}

      <div className="section-title">Detected content</div>
      <div className="card"><FindingsTable findings={r.findings} /></div>

      <div className="section-title">Prompt as stored (redacted)</div>
      <RedactedText text={r.prompt_text} />
      {r.response_text && (
        <>
          <div className="section-title">Response as stored (redacted)</div>
          <RedactedText text={r.response_text} />
        </>
      )}

      <div className="section-title">Integrity</div>
      <dl className="kv">
        <dt>Record ID</dt><dd className="mono">{r.id}</dd>
        {r.ledger && <><dt>Ledger entry</dt><dd><span className="row"><FileCheck2 size={14} />#{r.ledger.seq} <span className="mono muted truncate">{r.ledger.entry_hash.slice(0, 24)}</span></span></dd></>}
        {r.prompt_sha256 && <><dt>Body SHA-256</dt><dd className="mono muted">{r.prompt_sha256.slice(0, 32)}</dd></>}
        {r.compliance_token && <><dt>Compliance token</dt><dd><span className="row"><ShieldCheck size={14} />Signed and attached to the forwarded request</span></dd></>}
      </dl>

      {r.trace_id && (
        <>
          <div className="section-title">Trace</div>
          <div className="trace-row">
            <div className="grow">
              <div className="mono truncate">{r.trace_id}</div>
              <div className="muted" style={{ fontSize: 12 }}>OpenTelemetry trace with model, tokens, cost, latency and this policy decision</div>
            </div>
            {r.trace_url
              ? <a className="btn sm" href={r.trace_url} target="_blank" rel="noopener">Open trace<ExternalLink size={12} /></a>
              : <span className="muted" style={{ fontSize: 12 }}>Set OPENLIT_URL to link to it</span>}
          </div>
        </>
      )}

      {r.alerts?.length > 0 && (
        <>
          <div className="section-title">Related alerts</div>
          <div className="stack-sm">
            {r.alerts.map((a: any) => (
              <Link key={a.id} to={`/alerts/${a.id}`} className="row"><SeverityBadge level={a.severity} />{a.title}</Link>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

export function RequestDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  return <Drawer title="Interaction" sub={id} onClose={onClose}><RequestDetail id={id} /></Drawer>;
}

/** Shared table of interactions used on several pages. */
export function InteractionsTable(props: { items: any[]; onOpen: (id: string) => void; selected?: string | null; showUser?: boolean; showTool?: boolean }) {
  const showUser = props.showUser ?? true;
  const showTool = props.showTool ?? true;
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Time</th>
            {showUser && <th>User</th>}
            {showTool && <th>Tool</th>}
            <th>Outcome</th>
            <th>Detected</th>
            <th className="right">Tokens</th>
          </tr>
        </thead>
        <tbody>
          {props.items.map((r) => (
            <tr key={r.id} className={`clickable ${props.selected === r.id ? "selected" : ""}`} onClick={() => props.onOpen(r.id)}
              tabIndex={0} onKeyDown={(e) => e.key === "Enter" && props.onOpen(r.id)}>
              <td className="nowrap secondary">{fullDateTime(r.ts).replace(/,\s*\d{4}/, "")}</td>
              {showUser && <td><UserCell user={r.user} /></td>}
              {showTool && (
                <td>
                  <div>{r.app?.name ?? "Unknown"}</div>
                  <div className="sub">{r.host_app ?? r.model}</div>
                </td>
              )}
              <td><ActionBadge action={r.action} would={r.would_action} /></td>
              <td>
                {r.finding_count > 0 ? (
                  <div className="row-wrap">
                    <SeverityBadge level={r.severity} />
                    <span className="secondary">
                      {r.new_finding_count === r.finding_count
                        ? `${r.finding_count} ${r.finding_count === 1 ? "item" : "items"}`
                        : `${r.new_finding_count} new, ${r.finding_count - r.new_finding_count} seen before`}
                    </span>
                  </div>
                ) : <span className="muted">Nothing</span>}
              </td>
              <td className="right num secondary">{r.action === "blocked" || r.source !== "gateway" ? "" : num(r.input_tokens + r.output_tokens)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
