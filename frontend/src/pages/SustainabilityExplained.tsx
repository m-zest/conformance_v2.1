import { Link } from "react-router-dom";
import { ChevronLeft, ExternalLink } from "lucide-react";
import { useApi } from "../api";
import { Card, ErrorBox, PageHeader } from "../components/ui";
import { TRUST, TRUST_ORDER, TrustBadge } from "../components/sustain";

/* Numbers in the worked examples: enough digits to check with a calculator, in Wh and grams. */
function sig(n: number, digits = 4): string {
  if (n === 0) return "0";
  return n.toLocaleString("en-US", { maximumSignificantDigits: digits });
}
function show(value: any, unit: string): string {
  if (value == null) return "Not included";
  const scale = unit === "kWh" ? 1000 : unit === "kg" ? 1000 : 1;
  const label = unit === "kWh" ? "Wh" : unit === "kg" ? "g CO₂e" : unit === "g/kWh" ? "g CO₂e per kWh" : unit;
  if (typeof value === "object") {
    if (value.min == null && value.max == null) return "Not included";
    const lo = (value.min ?? 0) * scale, hi = (value.max ?? 0) * scale;
    return Math.abs(hi - lo) <= Math.abs(hi) * 1e-9 ? `${sig(lo)} ${label}` : `${sig(lo)} to ${sig(hi)} ${label}`;
  }
  return `${sig(Number(value) * scale)} ${label}`;
}

function Example({ title, example, empty }: { title: string; example: any; empty: string }) {
  if (!example) return <Card title={title}><p className="sub">{empty}</p></Card>;
  const steps = example.steps.filter((s: any) => s.label !== "The request");
  const request = example.steps.find((s: any) => s.label === "The request");
  return (
    <Card title={title} sub={<>A real request from this installation, <Link to={`/activity?id=${example.request_id}`}>{example.request_id.slice(0, 8)}</Link>{" "}
      <TrustBadge method={example.method} /></>}>
      <p className="sub" style={{ marginTop: 0 }}>{request?.text}</p>
      <div className="calc">
        {steps.map((s: any, n: number) => (
          <div key={s.label} style={{ display: "contents" }}>
            <span className={`calc-n ${s.label === "Total" ? "calc-total" : ""}`}>{n + 1}.</span>
            <span className={`calc-t ${s.label === "Total" ? "calc-total" : ""}`}><strong>{s.label}.</strong> {s.text}</span>
            <span className={`calc-v ${s.label === "Total" ? "calc-total" : ""}`}>{s.value == null ? "" : show(s.value, s.unit)}</span>
          </div>
        ))}
      </div>
      <p className="sub">Energy is shown in watt-hours (1,000 Wh = 1 kWh) and emissions in grams. CO₂e from electricity = Wh × g per kWh ÷ 1,000.</p>
    </Card>
  );
}

function Source(props: { name: string; provides: string; updates: string; reliability: string; state?: string; link?: string }) {
  return (
    <tr>
      <td style={{ fontWeight: 500 }}>{props.name}{props.link && <> <a href={props.link} target="_blank" rel="noopener"><ExternalLink size={11} /></a></>}
        {props.state && <div className="sub">{props.state}</div>}</td>
      <td>{props.provides}</td><td>{props.updates}</td><td>{props.reliability}</td>
    </tr>
  );
}

export default function SustainabilityExplained() {
  const sources = useApi<any>("/sustainability/sources");
  const examples = useApi<any>("/sustainability/examples");
  const back = <Link to="/sustainability" className="crumb"><ChevronLeft size={14} />Sustainability</Link>;
  const s = sources.data;
  const sampler = s?.power_sampler?.health;
  const meter = s?.platform_meter?.health;

  return (
    <div className="stack explain">
      <PageHeader title="Where the numbers come from" crumb={back}
        sub="How Conformance turns AI requests into energy and emissions figures, in plain words. About a five-minute read." />

      <Card title="The big picture">
        <div id="big-picture" className="flow" role="img" aria-label="AI request, then energy used, times how clean the electricity is, gives CO2e">
          <div className="flow-step"><strong>AI request</strong><span>Someone uses an AI tool. Conformance records the model, how many words (tokens) it wrote and how long it took.</span></div>
          <div className="flow-arrow" aria-hidden>→</div>
          <div className="flow-step"><strong>Energy used</strong><span>The electricity the computers needed for that request: read from our own servers, or estimated for cloud services.</span></div>
          <div className="flow-arrow" aria-hidden>×</div>
          <div className="flow-step"><strong>How clean the electricity is</strong><span>The average emissions of the electricity where the model runs: grams of CO₂e per kilowatt-hour.</span></div>
          <div className="flow-arrow" aria-hidden>=</div>
          <div className="flow-step"><strong>CO₂e</strong><span>The greenhouse gases caused, plus a share of the emissions from making the hardware.</span></div>
        </div>
      </Card>

      <Card title="Where the data comes from" flush>
        <div id="sources" />
        {sources.error && <div style={{ padding: 16 }}><ErrorBox message={`The list of sources could not be loaded: ${sources.error}`} /></div>}
        {s && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Source</th><th>What it provides</th><th>How often it updates</th><th>How reliable it is</th></tr></thead>
              <tbody>
                <Source name="Conformance's own request records" provides="Model, tool, time, and how many tokens went in and came out of every request."
                  updates="Every request, as it happens." reliability="Exact counts from the provider's response; a few providers do not report tokens, and those requests are marked." />
                <Source name="GPU reader (NVML)" provides="The power drawn by the graphics cards of our own model servers, ten times a second."
                  updates="Continuously, while a model runs." reliability="Read from the hardware: the most reliable figure we have."
                  state={sampler ? (sampler.gpu?.ok ? `Running: ${(sampler.gpu.devices ?? []).join(", ")}` : `Not reading: ${sampler.gpu?.error ?? "no GPU"}`) : "Not set up on this installation"} />
                <Source name="CodeCarbon" link="https://docs.codecarbon.io/" provides="The power of the processor (CPU) and memory of our own servers, and of the server running Conformance."
                  updates="Every second." reliability="Processor power is read from the hardware where the server allows it; otherwise CodeCarbon estimates it from how busy the processor is. Memory is always estimated. Each figure says which."
                  state={[["Model servers", sampler?.cpu_ram], ["Conformance server", meter?.cpu_ram]].filter(([, c]) => c)
                    .map(([who, c]: any) => c.ok ? `${who}: CodeCarbon ${c.codecarbon}, processor ${c.cpu_method}, memory estimated` : `${who}: not reading (${c.error})`)
                    .join("; ") || "Not set up on this installation"} />
                <Source name={`EcoLogits ${s.ecologits_version}`} link="https://ecologits.ai/latest/" provides="Estimated energy and hardware emissions of requests to cloud AI services, from the model's size and the tokens it wrote."
                  updates="With each EcoLogits release; history can be recalculated." reliability="An estimate, given as a range, because cloud providers do not publish exact figures." />
                <Source name="Electricity mix (Ember, via Our World in Data)" link={s.grid.source_url} provides="Average grams of CO₂e per kilowatt-hour of electricity for each country."
                  updates={`Yearly (data for ${s.grid.years.join(", ")}).${s.grid.hourly ? " Hourly values from Electricity Maps are switched on." : ""}`}
                  reliability="Published national statistics; a yearly average, so it does not show day-to-day changes." />
                <Source name="Model sizes (model cards)" provides={`The published size of ${s.open_models} open models that EcoLogits does not list; each links to its model card on the methodology page.`}
                  updates="When a model is added." reliability="As published by the model's makers." />
                <Source name="Company-provided figures" provides="Your organisation's own energy measurements, electricity factors or electricity-contract factors, where it supplied them."
                  updates="When an administrator changes them." reliability="As good as the figure supplied; each carries its source."
                  state={s.company && (s.company.grid_factors?.length || s.company.market_factors || s.company.energy_deployments?.length)
                    ? `In use: ${[s.company.grid_factors?.length ? `${s.company.grid_factors.length} electricity factors` : "", s.company.market_factors ? `${s.company.market_factors} contract factors` : "", s.company.energy_deployments?.length ? `energy for ${s.company.energy_deployments.join(", ")}` : ""].filter(Boolean).join(", ")}`
                    : "None supplied"} />
                <Source name="Everyday comparisons" link={s.equivalents.car.source_url}
                  provides={`Car: ${s.equivalents.car.label}, ${s.equivalents.car.gco2e_per_km} g CO₂e per km (${s.equivalents.car.source}, ${s.equivalents.car.year}). Electricity per person: ${s.equivalents.electricity.source}.`}
                  updates={`Retrieved ${s.equivalents.retrieved}.`} reliability="Published averages, used only to give a sense of scale." />
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div id="steps" />
      {examples.error && <ErrorBox message={`The worked examples could not be loaded: ${examples.error}`} />}
      {examples.data && (
        <>
          <Example title="How one request is calculated: a cloud model" example={examples.data.cloud}
            empty="There is no cloud request with a figure in this installation yet, so there is nothing real to show. It appears here after the first one." />
          <Example title="How one request is calculated: a model on our own servers" example={examples.data.local}
            empty="This installation has no request to a model on its own servers with a figure yet. It appears here after the first one." />
        </>
      )}

      <Card title="The four labels">
        <div id="labels" className="stack">
          {TRUST_ORDER.map((m) => (
            <div key={m}>
              <TrustBadge method={m} />
              <p style={{ margin: "6px 0 0" }}>{TRUST[m].help} {LABEL_WHEN[m]}</p>
            </div>
          ))}
          <p>Where a figure is a range, it is because cloud providers don't publish exact figures; the published method gives a low and a high value.</p>
        </div>
      </Card>

      <Card title="What's not included, and why">
        <ul id="not-included">
          <li><strong>Microsoft 365 Copilot and GitHub Copilot.</strong> Their usage reports don't say which model answered or how many tokens it used, so
            no published method applies. They are counted as "can't be estimated".</li>
          <li><strong>Requests that never reached a model</strong>, because Conformance blocked them. They used no AI energy.</li>
          <li><strong>Emissions based on your electricity contracts</strong> (market-based figures) are shown only where your organisation provided
            the contract factors. The main figure always uses the average electricity mix.</li>
          <li><strong>Manufacturing of CPU-only servers</strong>, unless an administrator enters the server's manufacturing footprint from the
            vendor's product data. GPU servers use EcoLogits' published hardware data.</li>
          <li><strong>The words sent to the model</strong> (input tokens) don't change cloud estimates yet: the published method models only the
            words the model writes.</li>
          <li><strong>The running of Conformance itself</strong> is shown separately as "Footprint of this governance platform" and never added to the
            AI requests' figures. If models run on the same server, that line includes their work too.</li>
        </ul>
      </Card>

      <Card title="How it fits company reporting">
        <div id="reporting" />
        <p>Under the EU's sustainability reporting rules (CSRD), companies report greenhouse gases in "scopes". Electricity used by servers your
          organisation runs belongs to <strong>Scope 2</strong>. AI services bought from cloud providers are purchased services, part of
          <strong> Scope 3</strong>. These figures are the activity data a sustainability team needs for both, with the method behind every number.
          The reporting rules ask for both the average-electricity-mix figure and, where available, the electricity-contract figure.</p>
        <p>Conformance does not decide whether your organisation must report, and it does not claim compliance. The EU AI Act's duty to document
          energy use applies to the companies that make AI models, not to companies that use them.</p>
      </Card>

      <Card title="How to check a figure yourself">
        <ol id="check">
          <li>On the Sustainability page, download the CSV. Each row is one request, with every input used.</li>
          <li>Pick a row. Emissions from electricity = <span className="mono">energy_kwh × grid_gco2e_per_kwh ÷ 1000</span>, for the low and the high value.</li>
          <li>Add <span className="mono">co2e_embodied_kg</span> (manufacturing). The result must equal <span className="mono">co2e_kg</span>.</li>
          <li>For our own servers: <span className="mono">(energy_gpu_kwh + energy_cpu_kwh + energy_ram_kwh) × pue</span> must equal <span className="mono">energy_kwh</span>.</li>
          <li>Compare the grid factor with the published source in the <span className="mono">grid_source</span> column.</li>
        </ol>
        <p className="sub">The automated tests check on every change that each exported row recalculates from its own columns.</p>
      </Card>
    </div>
  );
}

const LABEL_WHEN: Record<string, string> = {
  measured: "Used for models on our own servers when the power reader is running. Smaller parts, such as memory, may still be estimated; the details say which.",
  estimated: "Used for cloud AI services, and for our own servers when their power can't be read.",
  company_provided: "Used when an administrator enters the organisation's own figure, with its source.",
  not_estimable: "Used when the model, the number of tokens or the location is unknown, and for tools that report no usage details.",
};
