import { ReactNode, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { BookOpen, Download, HelpCircle, MapPin, Server, TriangleAlert } from "lucide-react";
import { useApi } from "../api";
import { BandChart, ChartCard } from "../components/charts";
import { Card, Empty, ErrorBox, Note, PageHeader, RangePicker, Segmented } from "../components/ui";
import {
  EXPLAINED, InfoTip, RangeBars, RangeNote, TRUST, TRUST_ORDER, TrustBadge, co2Words, distance, kwhWords, personTime,
} from "../components/sustain";
import { bucketLabel, co2, co2One, kwh, num, pct } from "../format";

type By = "tool" | "team" | "model" | "use_case";
const BY: [By, string][] = [["team", "Team"], ["tool", "Tool"], ["model", "Model"], ["use_case", "AI use case"]];

export function BasisNote() {
  return (
    <Note>
      Figures use the average mix of electricity where each model runs, and include a share of the hardware's
      manufacturing. <Link to={EXPLAINED}>Where the numbers come from</Link>
    </Note>
  );
}

/** Setup problems in plain words, each with what to do about it. */
export function SetupWarnings({ status }: { status: any }) {
  if (!status) return null;
  if (status.profile_error) {
    return (
      <Note tone="warn" icon={<TriangleAlert size={15} />}>
        No figures can be calculated because the sustainability settings file has an error. An administrator can see the
        details in <Link to="/settings">Settings</Link>: {status.profile_error}
      </Note>
    );
  }
  const other = [...new Set<string>((status.problems_plain ?? []).filter(Boolean))];
  return (
    <>
      {!status.enabled && (
        <Note tone="warn" icon={<TriangleAlert size={15} />}>
          Sustainability figures are switched off for this installation. An administrator can switch them on.
        </Note>
      )}
      {status.enabled && status.country_needed && !status.country_configured && (
        <Note tone="warn" icon={<MapPin size={15} />}>
          Set your data-centre country to improve accuracy. Until then, models on your own servers use the European
          average electricity mix. An administrator sets it in the sustainability settings (see <Link to="/settings">Settings</Link>).
        </Note>
      )}
      {status.enabled && status.country_needed && status.pue_set === false && (
        <Note tone="warn" icon={<TriangleAlert size={15} />}>
          The extra energy your data centre uses for cooling and power supply is not set, so it is not added to your own
          servers' figures. Typical values add 10% to 60% <InfoTip label="About data-centre overhead" anchor="steps">This is
          called PUE (power usage effectiveness): total data-centre energy divided by the servers' energy. An administrator
          sets it in the sustainability settings, typically between {status.pue_suggested}.</InfoTip>.
        </Note>
      )}
      {other.map((p: string) => <Note key={p} tone="warn" icon={<TriangleAlert size={15} />}>{p}</Note>)}
    </>
  );
}

function Headline(props: { title: string; value: string; sentence: ReactNode; tip: ReactNode; tipLabel: string; anchor?: string; foot?: ReactNode }) {
  return (
    <div className="card headline">
      <div className="headline-title">{props.title}
        <InfoTip label={props.tipLabel} anchor={props.anchor}>{props.tip}</InfoTip></div>
      <div className="headline-value">{props.value}</div>
      <p className="headline-text">{props.sentence}</p>
      {props.foot && <div className="headline-foot">{props.foot}</div>}
    </div>
  );
}

export default function Sustainability() {
  const [params] = useSearchParams();
  const [range, setRange] = useState(params.get("range") ?? "30d");
  const [by, setBy] = useState<By>(BY.some(([k]) => k === params.get("by")) ? (params.get("by") as By) : "team");
  const { data, error, loading } = useApi<any>(`/sustainability/summary?range=${range}`);
  const breakdown = useApi<any>(`/sustainability/breakdown?by=${by}&range=${range}`);
  const navigate = useNavigate();
  const activity = (filters: Record<string, string | null | undefined>) => {
    const qs = new URLSearchParams({ range });
    for (const [k, v] of Object.entries(filters)) if (v) qs.set(k, v);
    return `/activity?${qs.toString()}`;
  };
  const rangeLabel = { "24h": "in the last 24 hours", "7d": "in the last 7 days", "14d": "in the last 14 days", "30d": "in the last 30 days" }[range] ?? "in this period";

  const header = (
    <PageHeader title="Sustainability" sub="How much energy the AI requests passing through Conformance used, and the emissions that caused.">
      <RangePicker value={range} onChange={setRange} />
      <a className="btn" href={`/api/sustainability/export?format=csv&range=${range}`}><Download size={14} />CSV</a>
      <Link className="btn" to={EXPLAINED}><HelpCircle size={14} />Where the numbers come from</Link>
      <Link className="btn ghost" to="/sustainability/method"><BookOpen size={14} />Methodology</Link>
    </PageHeader>
  );
  if (error && !data) {
    return (
      <div className="stack">{header}
        <ErrorBox message={`The figures could not be loaded: ${error}. Try again in a moment; if it keeps happening, an administrator can check the gateway.`} />
      </div>
    );
  }
  if (!data) return <div className="stack">{header}</div>;

  const t = data.totals;
  const cov = data.coverage;
  const every = data.everyday;
  const series = data.series.map((p: any) => ({ label: bucketLabel(p.t, data.unit), min: p.co2e_kg_min, max: p.co2e_kg_max }));
  const nothing = t.requests === 0;
  const estimable = t.requests - (t.methods.not_estimable ?? 0);
  const partial = !nothing && cov.requests_pct != null && cov.requests_pct < 100;

  return (
    <div className="stack">
      {header}
      <SetupWarnings status={data.status} />

      {nothing ? (
        <Card>
          <Empty title={`No AI requests ${rangeLabel}`}>
            Figures appear here as soon as AI tools send requests through Conformance. Try a longer period above, or check
            with your administrator that your tools are connected. Older requests can be added with "Recalculate history"
            in <Link to="/settings">Settings</Link>.
          </Empty>
        </Card>
      ) : (
        <>
          <div className={`headlines ${loading ? "loading-fade" : ""}`}>
            <Headline title="Energy used" value={estimable ? kwhWords(t.energy_kwh) : "No figure yet"} tipLabel="About this figure" anchor="sources"
              sentence={estimable ? (
                <>AI requests {rangeLabel} used {kwhWords(t.energy_kwh)}, about the same as one person in {every.person_days.area_name} uses
                  in {personTime(every.person_days)}.</>
              ) : "None of the requests in this period has an energy figure yet."}
              tip={<>One person in {every.person_days.area_name} uses {num(every.person_days.kwh_per_day * 365)} kWh of electricity a
                year ({every.person_days.year}), counting all uses: homes, businesses and industry. Source: {every.person_days.source}.{" "}
                <a href={every.person_days.source_url} target="_blank" rel="noopener">Data</a>. <RangeNoteText /></>} />
            <Headline title="Greenhouse-gas emissions" value={estimable ? co2Words(t.co2e_kg) : "No figure yet"} tipLabel="About this figure" anchor="steps"
              sentence={estimable ? (
                <>That caused {co2Words(t.co2e_kg)} CO₂e, about the same as driving {distance(every.car_km)} in {every.car_km.label}.</>
              ) : "None of the requests in this period has an emissions figure yet."}
              tip={<>{every.car_km.label[0].toUpperCase() + every.car_km.label.slice(1)} emits {every.car_km.gco2e_per_km} g CO₂e per km,
                {" "}{every.car_km.note} ({every.car_km.year}). Source: {every.car_km.source}.{" "}
                <a href={every.car_km.source_url} target="_blank" rel="noopener">Data</a>. CO₂e (CO₂-equivalent) adds up all greenhouse
                gases as if they were CO₂.</>}
              foot={t.market_requests > 0 ? (
                <span>With your electricity contracts: {co2Words(t.co2e_market_kg)} for {num(t.market_requests)} requests{" "}
                  <InfoTip label="About this figure" anchor="reporting">This second figure uses emission factors your organisation provided for
                    its electricity contracts (market-based). The main figure above uses the average electricity mix (location-based).
                    Company reporting usually shows both.</InfoTip></span>
              ) : undefined} />
            <Headline title="Requests with a figure" value={cov.requests_pct == null ? "None" : pct(cov.requests_pct, 0)} tipLabel="About this figure" anchor="not-included"
              sentence={cov.requests_forwarded > 0 && cov.requests_with_figures >= cov.requests_forwarded
                ? <>All {num(cov.requests_forwarded)} requests have a figure.</>
                : <>{num(cov.requests_with_figures)} of {num(cov.requests_forwarded)} requests have a figure; the rest can't be estimated{" "}
                  (<a href="#gaps">see why</a>).</>}
              tip={<>A request has no figure when something a published method needs is missing, for example the number of words the
                model wrote. We show no number rather than a guess.</>} />
          </div>

          {partial && (
            <Note icon={<TriangleAlert size={15} />}>
              The totals cover only the requests that have a figure, so the real total is higher. <a href="#gaps">See which requests are missing and why</a>.
            </Note>
          )}

          <Card title={<>How sure are we? <InfoTip label="About the labels" anchor="labels">Every figure carries one of four labels
            that say how it was obtained. Hover over a label for a one-line explanation.</InfoTip></>}
            sub="Every figure says how it was obtained. Click a label to see those requests.">
            <div className="trust-grid">
              {TRUST_ORDER.map((m) => (
                <Link key={m} className="trust-item" to={activity({ impact_method: m })} title={TRUST[m].help}>
                  <TrustBadge method={m} />
                  <span className="trust-count">{num(t.methods[m] ?? 0)} requests</span>
                  <span className="trust-help">{TRUST[m].help}</span>
                </Link>
              ))}
            </div>
          </Card>

          <Card title={<>Who and what caused the emissions <RangeNote /></>}
            sub="Sorted from the largest. The darker part of each bar is the low estimate, the lighter part reaches the high one. Click a bar to see the requests."
            actions={<Segmented label="Group by" value={by} options={BY} onChange={setBy} />}>
            {breakdown.error && <ErrorBox message={`This breakdown could not be loaded: ${breakdown.error}`} />}
            {breakdown.data && (
              <>
                <RangeBars format={(r) => co2(r)} empty="Nothing in this period"
                  items={breakdown.data.items.filter((i: any) => i.requests > (i.methods.not_estimable ?? 0)).map((i: any, n: number) => ({
                    key: i.key, top: n < 3,
                    label: by === "use_case" && i.link.use_cases?.length ? i.link.use_cases.map((u: any) => `${u.ref} ${u.name}`).join("; ") : i.label,
                    range: i.co2e_kg, hint: `${i.label}: ${co2Words(i.co2e_kg)} CO₂e from ${num(i.requests)} requests`,
                    to: activity({ app_id: i.link.app_id, team: i.link.team, model: i.link.model, impact_method: "any" }),
                  }))} />
                <details className="as-table">
                  <summary>Show as a table</summary>
                  <div className="table-wrap">
                    <table className="table">
                      <thead><tr><th>{BY.find(([k]) => k === by)?.[1]}</th><th className="right">Requests</th><th>How obtained</th>
                        <th className="right">Energy</th><th className="right">CO₂e</th><th className="right">CO₂e per 1,000 requests</th></tr></thead>
                      <tbody>
                        {breakdown.data.items.map((i: any) => {
                          const none = i.requests === (i.methods.not_estimable ?? 0);
                          return (
                            <tr key={i.key} className="clickable" onClick={() => navigate(activity({ app_id: i.link.app_id, team: i.link.team, model: i.link.model, impact_method: "any" }))}>
                              <td style={{ fontWeight: 500, maxWidth: 320 }}>{i.label}</td>
                              <td className="right num">{num(i.requests)}</td>
                              <td><div className="chips">{TRUST_ORDER.filter((m) => i.methods[m]).map((m) => <TrustBadge key={m} method={m} count={i.methods[m]} />)}</div></td>
                              <td className="right num nowrap">{none ? <span className="muted">None</span> : kwh(i.energy_kwh)}</td>
                              <td className="right num nowrap">{none ? <span className="muted">None</span> : co2(i.co2e_kg)}</td>
                              <td className="right num nowrap">{i.co2e_per_1k_requests ? co2(i.co2e_per_1k_requests) : <span className="muted">None</span>}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </details>
              </>
            )}
          </Card>

          <div className="grid cols-2-1">
            <ModelComparison items={data.comparison} />
            <PlatformCard platform={data.platform} />
          </div>

          <ChartCard title="Emissions over time" sub="CO₂e per period, low and high estimate" fade={loading}
            table={{ columns: ["Period", "CO₂e low", "CO₂e high"], rows: series.map((p: any) => [p.label, co2One(p.min), co2One(p.max)]) }}>
            <BandChart name="CO₂e" data={series} format={(n) => (n === 0 ? "0" : co2One(n))} formatRange={(a, b) => co2({ min: a, max: b })} />
          </ChartCard>

          <div className="grid cols-2">
            <Card title="Why some requests have no figure" sub="We show no number rather than a guess" flush>
              <div id="gaps" />
              {data.gaps.length === 0 ? <Empty title="Every request in this period has a figure" /> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Reason</th><th className="right">Requests</th></tr></thead>
                    <tbody>
                      {data.gaps.map((g: any) => (
                        <tr key={g.reason} className={g.observed ? "" : "clickable"}
                          onClick={() => !g.observed && navigate(activity({ impact_method: "not_estimable" }))}>
                          <td>{plainReason(g.reason)}{g.observed && <div className="sub"><Link to="/copilot">Copilot usage</Link></div>}</td>
                          <td className="right num">{num(g.requests)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
            <Card title={<>How clean the electricity is <InfoTip label="About electricity mixes" anchor="sources">The grams of CO₂e
              emitted for each kilowatt-hour of electricity in the country where a model runs, averaged over the year (or over the hour
              when hourly data is switched on).</InfoTip></>} sub="Where the models ran, and the electricity mix used for each" flush>
              {data.zones.length === 0 ? <Empty title="No requests with a figure in this period" /> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Where</th><th className="right">Requests</th><th className="right">g CO₂e per kWh</th><th>Source</th></tr></thead>
                    <tbody>
                      {data.zones.flatMap((z: any) => z.factors.map((f: any, idx: number) => (
                        <tr key={`${z.zone}-${idx}`} className="clickable" onClick={() => navigate(activity({ zone: z.zone }))}>
                          <td><div style={{ fontWeight: 500 }}>{z.name}</div><div className="sub">{f.note}</div></td>
                          <td className="right num">{idx === 0 ? num(z.requests) : ""}</td>
                          <td className="right num">{num(f.gco2e_per_kwh)}</td>
                          <td className="secondary" style={{ fontSize: 12.5 }}>
                            {f.basis === "company_provided" ? "Company-provided" : f.basis === "hourly" ? "Hourly" : `Yearly average, ${f.year ?? ""}`}
                            <div className="sub">{f.source}</div>
                          </td>
                        </tr>
                      )))}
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

/** Stored reasons are written for administrators; say them in plain words on this page. */
function plainReason(reason: string): string {
  const unknown = reason.match(/^Model '(.+)' is not in EcoLogits and has no published size in the profile$/);
  if (unknown) return `The model "${unknown[1]}" is not in the published method's list and its size is not known`;
  if (reason.startsWith("CPU-only local inference needs")) return "A model on your own CPU server had no power reading and no server power set";
  if (reason.startsWith("Observed tool")) return "A tool whose usage reports don't include the model or the number of tokens";
  if (reason.startsWith("No output tokens")) return "The provider did not report how many tokens the model wrote";
  return reason.replace(/ in the profile/g, " in the sustainability settings");
}

function RangeNoteText() {
  return <>Where a figure is a range, it is because cloud providers don't publish exact figures.</>;
}

function ModelComparison({ items }: { items: any[] }) {
  const comparable = items.filter((m) => m.comparable && m.co2e_per_1k_requests);
  const others = items.filter((m) => !m.comparable);
  return (
    <Card title={<>Which models are cleaner? <InfoTip label="About this comparison" anchor="labels">CO₂e per 1,000 requests for each
      model, on your own servers and in the cloud. Only models whose figures include the same parts (electricity with the data
      centre's overhead, and hardware manufacturing) are compared, so the comparison is fair.</InfoTip></>}
      sub="CO₂e per 1,000 requests; lower is cleaner">
      {comparable.length === 0 ? (
        <Empty title="No models can be compared fairly yet">
          {others.length ? "The models used in this period are missing parts of their footprint; see below." : "No model has a figure in this period."}
        </Empty>
      ) : (
        <RangeBars format={(r) => co2(r)} items={comparable.map((m) => ({
          key: m.model, range: m.co2e_per_1k_requests, hint: `${m.model}: ${co2Words(m.co2e_per_1k_requests)} per 1,000 requests`,
          label: <span className="mono">{m.model}</span>,
          tag: <span className={`badge ${m.kind === "cloud" ? "outline" : "accent"} kind-tag`}>{m.kind === "cloud" ? "Cloud" : "Own servers"}</span>,
        }))} />
      )}
      {others.length > 0 && (
        <div className="not-compared">
          <div className="sub">Not compared, because part of their footprint is missing:</div>
          <ul>{others.map((m) => <li key={m.model}><span className="mono">{m.model}</span>: {m.not_comparable_because}</li>)}</ul>
        </div>
      )}
    </Card>
  );
}

function PlatformCard({ platform }: { platform: any }) {
  const title = <>Footprint of this governance platform <InfoTip label="About the platform footprint" anchor="platform">The energy of the
    server that runs Conformance itself (its gateway, database and monitoring), read with CodeCarbon. It is shown on its own and never
    added to the AI requests' figures.</InfoTip></>;
  if (!platform?.configured) {
    return (
      <Card title={title}>
        <Empty title="Not set up">An administrator can switch on the platform meter to show what running Conformance itself costs in energy and emissions.</Empty>
      </Card>
    );
  }
  if (!platform.periods) {
    return (
      <Card title={title}>
        <Empty title="Waiting for the first reading">
          {platform.status?.error ? `${platform.status.error}. ` : ""}Readings are stored every five minutes; check back shortly.
        </Empty>
      </Card>
    );
  }
  const measured = (platform.cpu_methods ?? []).includes("measured") && platform.cpu_methods.length === 1;
  return (
    <Card title={title} sub={`Over ${platform.hours >= 2 ? `${num(platform.hours)} hours` : `${num(platform.hours * 60)} minutes`} with readings in this period`}>
      <div className="platform">
        <div><div className="sub">Energy</div><div className="platform-value">{kwh({ min: platform.energy_kwh, max: platform.energy_kwh })}</div></div>
        <div><div className="sub">Emissions</div><div className="platform-value">{co2({ min: platform.co2e_kg, max: platform.co2e_kg })} CO₂e</div></div>
      </div>
      <p className="headline-text">
        <TrustBadge method={measured ? "measured" : "estimated"} />{" "}
        {measured ? "Processor power read from the hardware" : "Processor power estimated by CodeCarbon from its load, because this server does not expose its energy counters"};
        memory estimated. <Server size={12} /> Electricity mix of {platform.zone_name}: {num(platform.grid_gco2e_per_kwh)} g CO₂e per kWh ({platform.grid_year}).
      </p>
      {platform.co2e_market_kg != null && <p className="sub">With your electricity contracts: {co2({ min: platform.co2e_market_kg, max: platform.co2e_market_kg })} CO₂e.</p>}
    </Card>
  );
}
