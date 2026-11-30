import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { BookOpen, Download, MapPin, TriangleAlert } from "lucide-react";
import { useApi } from "../api";
import { BandChart, ChartCard } from "../components/charts";
import { Card, Empty, ErrorBox, MethodBadge, Note, PageHeader, RangePicker, Segmented, Stat } from "../components/ui";
import { bucketLabel, co2, co2One, kwh, litres, num, pct } from "../format";

type By = "tool" | "team" | "model" | "use_case";
const BY: [By, string][] = [["tool", "Tool"], ["team", "Team"], ["model", "Model"], ["use_case", "AI use case"]];
const METHODS = ["measured", "estimated", "company_provided", "not_estimable"];

export function BasisNote() {
  return (
    <Note>
      Location-based figures: energy times the average emission factor of the grid where each model runs.
      Market-based figures (green-energy contracts, certificates) are not included. Estimates are shown as a range
      from low to high. <Link to="/sustainability/method">How the figures are made</Link>
    </Note>
  );
}

export function SetupWarnings({ status }: { status: any }) {
  if (!status) return null;
  if (status.profile_error) {
    return <Note tone="warn" icon={<TriangleAlert size={15} />}>The sustainability profile could not be loaded, so no figures are calculated: {status.profile_error}</Note>;
  }
  return (
    <>
      {!status.enabled && <Note tone="warn" icon={<TriangleAlert size={15} />}>Sustainability figures are switched off (SUSTAINABILITY_ENABLED=false).</Note>}
      {status.enabled && status.country_needed && !status.country_configured && (
        <Note tone="warn" icon={<MapPin size={15} />}>
          Data-centre country not configured. Local and on-premises models use the EU-27 average until
          <span className="mono"> installation.country </span>is set in the profile. <Link to="/settings">Settings</Link>
        </Note>
      )}
      {(status.problems ?? []).filter((p: string) => !p.includes("country is not configured")).map((p: string) => (
        <Note key={p} tone="warn" icon={<TriangleAlert size={15} />}>{p}</Note>
      ))}
    </>
  );
}

function MethodMix({ methods, linkFor }: { methods: Record<string, number>; linkFor?: (m: string) => string }) {
  return (
    <div className="chips">
      {METHODS.filter((m) => methods[m]).map((m) => linkFor
        ? <Link key={m} to={linkFor(m)} title="Show these requests in Activity"><MethodBadge method={m} count={methods[m]} /></Link>
        : <MethodBadge key={m} method={m} count={methods[m]} />)}
    </div>
  );
}

export default function Sustainability() {
  const [params] = useSearchParams();
  const [range, setRange] = useState(params.get("range") ?? "30d");
  const [by, setBy] = useState<By>(BY.some(([k]) => k === params.get("by")) ? (params.get("by") as By) : "tool");
  const { data, error, loading } = useApi<any>(`/sustainability/summary?range=${range}`);
  const breakdown = useApi<any>(`/sustainability/breakdown?by=${by}&range=${range}`);
  const navigate = useNavigate();
  const activity = (filters: Record<string, string | null | undefined>) => {
    const qs = new URLSearchParams({ range });
    for (const [k, v] of Object.entries(filters)) if (v) qs.set(k, v);
    return `/activity?${qs.toString()}`;
  };

  const header = (
    <PageHeader title="Sustainability" sub="Energy use and greenhouse-gas emissions of the AI traffic recorded by the gateway.">
      <RangePicker value={range} onChange={setRange} />
      <a className="btn" href={`/api/sustainability/export?format=csv&range=${range}`}><Download size={14} />CSV</a>
      <a className="btn" href={`/api/sustainability/export?format=json&range=${range}`}><Download size={14} />JSON</a>
      <Link className="btn ghost" to="/sustainability/method"><BookOpen size={14} />Methodology</Link>
    </PageHeader>
  );
  if (error && !data) return <div className="stack">{header}<ErrorBox message={error} /></div>;
  if (!data) return <div className="stack">{header}</div>;

  const t = data.totals;
  const cov = data.coverage;
  const series = data.series.map((p: any) => ({ label: bucketLabel(p.t, data.unit), min: p.co2e_kg_min, max: p.co2e_kg_max }));
  const nothing = t.requests === 0;

  return (
    <div className="stack">
      {header}
      <SetupWarnings status={data.status} />
      <BasisNote />

      {nothing ? (
        <Card>
          <Empty title="No figures for this period">
            Figures appear for requests that pass through the gateway once sustainability is enabled. Past requests can be
            added with the recompute command in Settings.
          </Empty>
        </Card>
      ) : (
        <>
          <div className={`metrics ${loading ? "loading-fade" : ""}`}>
            <Stat label="Greenhouse-gas emissions, CO₂e" value={co2(t.co2e_kg) || "None"}
              foot={`incl. ${co2(t.co2e_embodied_kg)} hardware`} />
            <Stat label="Energy" value={kwh(t.energy_kwh) || "None"} foot="With data-centre overhead" />
            <Stat label="Water" value={litres(t.water_l) || "None"} foot="Cooling and electricity" />
            <Stat label="Per 1,000 requests" value={t.co2e_per_1k_requests ? co2(t.co2e_per_1k_requests) : "None"} foot="CO₂e" />
            <Stat label="Requests with figures" value={cov.requests_pct == null ? "None" : pct(cov.requests_pct, 0)}
              foot={`${num(cov.requests_with_figures)} of ${num(cov.requests_forwarded)} forwarded`} to={activity({ impact_method: "any" })} />
          </div>

          <div className="grid cols-2-1">
            <ChartCard title="Emissions over time" sub="CO₂e, low and high estimate" fade={loading}
              table={{ columns: ["Period", "CO₂e low", "CO₂e high"], rows: series.map((p: any) => [p.label, co2One(p.min), co2One(p.max)]) }}>
              <BandChart name="CO₂e" data={series} format={(n) => (n === 0 ? "0" : co2One(n))} formatRange={(a, b) => co2({ min: a, max: b })} />
            </ChartCard>
            <Card title="How the figures were made" sub="Requests by method">
              <div className="stack">
                <MethodMix methods={t.methods} linkFor={(m) => activity({ impact_method: m })} />
                <dl className="kv" style={{ gridTemplateColumns: "minmax(0, 1fr) max-content" }}>
                  <dt>Share of tokens with figures</dt><dd className="num right">{cov.tokens_pct == null ? "None" : pct(cov.tokens_pct, 0)}</dd>
                  <dt>Not estimable</dt><dd className="num right">{num(cov.requests_not_estimable)}</dd>
                  {cov.requests_not_assessed > 0 && (<><dt>Not yet assessed</dt><dd className="num right">{num(cov.requests_not_assessed)}</dd></>)}
                  <dt>Hourly grid data</dt><dd className="right">{data.status.hourly_grid ? "On" : "Off, yearly averages"}</dd>
                  <dt>GPU power readings</dt><dd className="right">{data.status.power_sampler ? "Configured" : "Off"}</dd>
                  <dt>EcoLogits</dt><dd className="right mono">{data.status.ecologits_version}</dd>
                </dl>
              </div>
            </Card>
          </div>

          <Card title="Breakdown" sub="Totals are ranges; per 1,000 requests counts requests with figures"
            actions={<Segmented label="Group by" value={by} options={BY} onChange={setBy} />} flush>
            {breakdown.error && <div style={{ padding: 16 }}><ErrorBox message={breakdown.error} /></div>}
            {breakdown.data && breakdown.data.items.length === 0 && <Empty title="Nothing in this period" />}
            {breakdown.data && breakdown.data.items.length > 0 && (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr><th>{BY.find(([k]) => k === by)?.[1]}</th><th className="right">Requests</th><th>Method</th>
                      <th className="right">Energy</th><th className="right">CO₂e</th><th className="right">CO₂e per 1,000 requests</th></tr>
                  </thead>
                  <tbody>
                    {breakdown.data.items.map((i: any) => {
                      const none = i.requests === (i.methods.not_estimable ?? 0);
                      return (
                      <tr key={i.key} className="clickable" title="Show these requests in Activity"
                        onClick={() => navigate(activity({ app_id: i.link.app_id, team: i.link.team, model: i.link.model, impact_method: "any" }))}>
                        <td style={{ fontWeight: 500, maxWidth: 320 }} className={by === "model" ? "mono" : ""}>
                          {by === "use_case" && i.link.use_cases?.length
                            ? i.link.use_cases.map((u: any, n: number) => (
                              <span key={u.id}>{n > 0 && "; "}<Link to={`/inventory?id=${u.id}`} onClick={(e) => e.stopPropagation()}>{u.ref}</Link></span>
                            ))
                            : null}
                          {by === "use_case" && i.link.use_cases?.length
                            ? <div className="sub">{i.link.use_cases.map((u: any) => u.name).join("; ")}</div>
                            : i.label}
                        </td>
                        <td className="right num">{num(i.requests)}</td>
                        <td><MethodMix methods={i.methods} /></td>
                        <td className="right num nowrap">{none ? <span className="muted">None</span> : kwh(i.energy_kwh)}</td>
                        <td className="right num nowrap">{none ? <span className="muted">None</span> : co2(i.co2e_kg)}</td>
                        <td className="right num nowrap">{i.co2e_per_1k_requests ? co2(i.co2e_per_1k_requests) : <span className="muted">None</span>}</td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <div className="grid cols-2">
            <Card title="Grid emission factors in use" sub="Where the models run, and the factor applied" flush>
              {data.zones.length === 0 ? <Empty title="No factors used in this period" /> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Zone</th><th className="right">Requests</th><th className="right">g CO₂e/kWh</th><th>Source</th></tr></thead>
                    <tbody>
                      {data.zones.flatMap((z: any) => z.factors.map((f: any, idx: number) => (
                        <tr key={`${z.zone}-${idx}`} className="clickable" title="Show these requests in Activity"
                          onClick={() => navigate(activity({ zone: z.zone }))}>
                          <td><div style={{ fontWeight: 500 }}>{z.name}</div><div className="sub">{f.note}</div></td>
                          <td className="right num">{idx === 0 ? num(z.requests) : ""}</td>
                          <td className="right num">{num(f.gco2e_per_kwh)}</td>
                          <td className="secondary" style={{ fontSize: 12.5 }}>
                            {f.basis === "company_provided" ? "Company-provided" : f.basis === "hourly" ? "Hourly" : `Yearly ${f.year ?? ""}`}
                            <div className="sub">{f.source}</div>
                          </td>
                        </tr>
                      )))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
            <Card title="Coverage gaps" sub="Requests without figures, and why" flush>
              {data.gaps.length === 0 ? <Empty title="Every request in this period has figures" /> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Reason</th><th className="right">Requests</th></tr></thead>
                    <tbody>
                      {data.gaps.map((g: any) => (
                        <tr key={g.reason} className={g.observed ? "" : "clickable"}
                          onClick={() => !g.observed && navigate(activity({ impact_method: "not_estimable" }))}>
                          <td>{g.reason}{g.observed && <div className="sub"><Link to="/copilot">Copilot usage</Link></div>}</td>
                          <td className="right num">{num(g.requests)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
