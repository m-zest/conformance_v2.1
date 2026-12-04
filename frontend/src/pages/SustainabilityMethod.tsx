import { Link } from "react-router-dom";
import { ChevronLeft, ExternalLink } from "lucide-react";
import { useApi } from "../api";
import { Card, ErrorBox, MethodBadge, PageHeader } from "../components/ui";
import { num } from "../format";
import { SetupWarnings } from "./Sustainability";

const METHOD_TEXT: [string, string][] = [
  ["measured", "Local models on the installation's own servers with the power sampler running. GPU board power is read through NVML ten times a second; CPU and RAM energy through CodeCarbon once a second. A request is labelled Measured when its main processor (the GPU, or the CPU on a CPU-only server) was read from the hardware. Parts CodeCarbon can only estimate (CPU power without readable RAPL counters, RAM always) are labelled Estimated per component. When requests overlap, each moment's energy is shared between them by time overlap times output tokens. The energy is multiplied by the installation's PUE, and hardware manufacturing is added per GPU-hour (EcoLogits' hardware model) or per CPU-server hour."],
  ["estimated", "Cloud models and local models without a power reading. EcoLogits, an open-source life-cycle method, estimates the energy of generating the output tokens from the model's size, the hardware, and the data centre's overhead (PUE), as a low and a high value, plus a share of hardware manufacturing. Models EcoLogits does not list are estimated with its formula and the size published on the model card, linked below. CPU-only local inference without the sampler is the request's duration times the server power set in the profile, times the PUE."],
  ["company_provided", "Figures your organisation supplies in the profile: its own measured energy per 1,000 output tokens for a deployment, its own grid emission factor for a country, or a market-based factor for its electricity contracts. Each carries the source you give."],
  ["not_estimable", "No figure, never a guess: tools observed from vendor logs (no token counts or model), requests without output tokens, models with neither an EcoLogits entry nor a published size, and deployments without a known country. The reason is stored with each request."],
];

export default function SustainabilityMethod() {
  const { data, error } = useApi<any>("/sustainability/method");
  const back = <Link to="/sustainability" className="crumb"><ChevronLeft size={14} />Sustainability</Link>;
  if (error) return <div className="stack"><PageHeader title="Methodology" crumb={back} /><ErrorBox message={error} /></div>;
  if (!data) return <PageHeader title="Methodology" crumb={back} />;
  return (
    <div className="stack">
      <PageHeader title="Methodology" crumb={back}
        sub="What is measured, what is estimated, the sources behind every factor, and how the figures relate to climate reporting." />
      <SetupWarnings status={data.status} />

      <Card title="Basis">
        <div className="prose">
          <p>{data.basis}</p>
          <p>
            Greenhouse-gas emissions (CO₂e) have two parts. <strong>Electricity:</strong> the energy of the request times the
            grid emission factor of the country where the model runs. <strong>Hardware:</strong> a share of the GPUs' and
            servers' manufacturing emissions: from EcoLogits for estimated figures, and from EcoLogits' hardware model per GPU-hour
            for measured ones. Energy includes the data centre's overhead (PUE): EcoLogits' own for cloud estimates, the
            installation's <span className="mono">installation.pue</span> for its own servers. Input tokens do not change EcoLogits
            estimates yet; it models generation only. <Link to="/sustainability/explained">A plain-language explanation</Link>.
          </p>
        </div>
      </Card>

      <Card title="Methods" flush>
        <div className="table-wrap">
          <table className="table">
            <tbody>
              {METHOD_TEXT.map(([m, text]) => (
                <tr key={m}><td style={{ width: 1 }} className="nowrap"><MethodBadge method={m} /></td><td>{text}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid cols-2">
        <Card title="Yearly grid emission factors" flush
          sub={<span>{data.grid_factors.source}. <a href={data.grid_factors.source_url} target="_blank" rel="noopener">Source<ExternalLink size={11} /></a> Lifecycle basis. Hourly values replace them when an Electricity Maps key is configured.</span>}>
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            <table className="table">
              <thead><tr><th>Country or zone</th><th className="right">g CO₂e/kWh</th><th className="right">Year</th></tr></thead>
              <tbody>
                {data.grid_factors.items.map((f: any) => (
                  <tr key={f.zone}><td>{f.name} <span className="muted mono" style={{ fontSize: 12 }}>{f.zone}</span></td>
                    <td className="right num">{num(f.gco2e_per_kwh)}</td><td className="right num">{f.year}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <div className="stack">
          <Card title="Where models run" sub="From this installation's profile; the first match decides" flush>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Deployment</th><th>Provider</th><th>Region or type</th></tr></thead>
                <tbody>
                  {data.deployments.map((d: any) => (
                    <tr key={d.name}>
                      <td>{d.name}{d.company_energy && <div className="sub">Company-provided energy</div>}</td>
                      <td className="mono" style={{ fontSize: 12.5 }}>{d.provider}</td>
                      <td className="secondary">{[d.region, d.deployment_type, d.hardware].filter(Boolean).join(", ") || "Provider default"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title="Provider defaults" sub="Used for direct APIs that do not let you choose a region, labelled as defaults" flush>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Provider</th><th>Data-centre country</th><th>PUE</th></tr></thead>
                <tbody>
                  {Object.entries(data.provider_defaults).map(([name, d]: [string, any]) => (
                    <tr key={name}><td className="mono" style={{ fontSize: 12.5 }}>{name}</td><td>{d.location}</td><td className="mono" style={{ fontSize: 12.5 }}>{d.pue}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      </div>

      <Card title="Open-weight model sizes" sub="For models EcoLogits does not list; parameters in billions, active per token" flush>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Model</th><th className="right">Total</th><th className="right">Active</th><th>Source</th></tr></thead>
            <tbody>
              {data.open_models.map((m: any) => (
                <tr key={m.id}>
                  <td className="mono">{m.id}</td><td className="right num">{m.total_b}</td><td className="right num">{m.active_b}</td>
                  <td><a href={m.source} target="_blank" rel="noopener">{m.source.replace("https://", "")}<ExternalLink size={11} /></a>
                    <div className="sub">{m.source_text}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="Using the figures in climate reporting">
        <div className="prose">
          <p>
            The export gives activity data with its method, factors and versions, so a sustainability team can follow and
            repeat every number. In the terms of the CSRD climate standard (ESRS E1): electricity used by servers your
            organisation runs belongs to <strong>Scope 2</strong>; AI services bought from cloud providers are purchased
            services in <strong>Scope 3</strong> (category 1). These figures are <strong>location-based</strong>.
            Conformance supplies data and method; it does not determine reporting obligations or claim compliance.
          </p>
          <p>
            The EU AI Act's duty to document a model's energy consumption (Article 53 with Annex XI) applies to providers of
            general-purpose AI models, not to organisations that use them. Publishing these figures is voluntary transparency.
          </p>
        </div>
      </Card>
    </div>
  );
}
