# Sustainability

Conformance records the energy use and greenhouse-gas emissions (CO₂e) of every AI request that passes through the gateway, and shows them by tool, team, model and AI use case. Nothing is filled in by guessing: every figure carries the method behind it, and requests that cannot be assessed are counted and shown as gaps.

A plain-language explanation for colleagues and auditors is in [SUSTAINABILITY_EXPLAINED.txt](SUSTAINABILITY_EXPLAINED.txt).

Contents: [1. What the figures are](#1-what-the-figures-are) · [2. Methods](#2-methods) · [3. Configuration](#3-configuration) · [4. Where to see them](#4-where-to-see-them) · [5. Climate reporting](#5-climate-reporting) · [6. Verifying a figure](#6-verifying-a-figure) · [7. Licences and wording](#7-licences-and-wording) · [8. Limits](#8-limits) · [9. Operations](#9-operations)

## 1. What the figures are

For each request: energy (kWh), CO₂e (kg) split into electricity and hardware manufacturing, water (litres), abiotic resource depletion and primary energy, each as a low and a high value where the method gives a range.

**Location-based.** CO₂e from electricity is the request's energy times the average emission factor of the grid where the model runs. Market-based figures (green-energy contracts, guarantees of origin, certificates) are not included. The console and every export say so.

**Energy includes data-centre overhead** (PUE): EcoLogits' own value per provider for cloud estimates, and the installation's `installation.pue` for its own servers (measured and CPU-only figures). Without a PUE in the profile, 1.0 is used and the console warns "PUE not set".

**Hardware manufacturing is included** for every method except company-provided energy: from EcoLogits for estimated figures, and from EcoLogits' hardware model per GPU-hour (or the configured CPU server) for the installation's own servers. See [Hardware manufacturing](#hardware-manufacturing-of-your-own-servers).

**Market-based figures** are shown next to the location-based ones only where the profile has a company-provided market-based factor (`grid.market_factors`).

**The governance platform's own footprint** (the machine running Conformance) is a separate line, never added to request figures. See [Footprint of the governance platform](#footprint-of-the-governance-platform).

## 2. Methods

| Method | Applies to | How |
|---|---|---|
| **Measured** | Local models on the installation's own servers with the energy reader (`power-sampler/`) running, when the main processor's power is read from the hardware: the GPU on a GPU server, the CPU on a CPU-only server | GPU board power through NVML ten times a second; CPU and RAM energy through [CodeCarbon](https://docs.codecarbon.io/) (MIT, pinned at 3.3.2) once a second. CodeCarbon reads CPU power from Intel RAPL counters where the machine exposes them; otherwise it estimates it from CPU load and rated power (TDP), and that part is labelled *estimated* per component (`cpu_energy_method`). RAM is always CodeCarbon's estimate from the installed memory. When requests overlap, each moment's GPU, CPU and RAM energy is split between the requests running in it by time overlap times output tokens; idle time is attributed to nobody. The total is multiplied by the PUE, and hardware manufacturing is added (below) |
| **Estimated** | Cloud models; local models without a power reading; local models whose main processor CodeCarbon could only estimate; CPU-only local inference without the reader | [EcoLogits](https://ecologits.ai) (MPL-2.0, version pinned in `backend/requirements.txt`) for models it lists: a life-cycle method that estimates GPU and server energy from the model's size and the generated tokens, plus a share of hardware manufacturing. For open-weight models EcoLogits does not list, its own formula with the size published on the model card (`backend/app/sustainability/data/models.yaml`, each entry with its link). CPU-only local inference without the reader: the request's duration times the server power set in the profile, times the PUE |
| **Company-provided** | Deployments or countries where the installation supplies its own figure | Energy per 1,000 output tokens for a deployment, or an emission factor for a country, from the profile, with the source given there. Market-based factors are company-provided too, and shown as a second figure |
| **Not estimable** | Everything else | Observed tools (Microsoft 365 Copilot, GitHub Copilot: vendor logs without token counts or model), requests without output tokens, unknown models, deployments without a known country. The reason is stored with the request |

Blocked requests never reach a model, so they have no figure and do not count as gaps.

### Grid emission factors

1. **Company-provided** factor for the country, if the profile has one.
2. **Hourly** carbon intensity from [Electricity Maps](https://www.electricitymaps.com) when `ELECTRICITYMAPS_API_KEY` is set (lifecycle basis, cached per zone and hour; the current, not yet final hour is never used). If the hourly value is unavailable, the yearly factor is used and labelled. The free Electricity Maps plan is for personal and test use; commercial use needs a licence.
3. **Yearly** factor bundled with Conformance: Ember (2026) with processing by Our World in Data, "Lifecycle carbon intensity of electricity generation" ([source](https://ourworldindata.org/grapher/carbon-intensity-electricity)), latest year per country (2025; Iceland 2024). It covers the EU-27, Iceland, Norway, the United Kingdom, Switzerland and the countries of common cloud regions, plus the EU-27 and world averages. Liechtenstein is not in the source and uses the EU-27 average, labelled. These are the same values EcoLogits 0.12 uses. Rebuild the table with `scripts/grid-factors-from-owid.py`.

### Where a model runs

The profile maps each request to a provider and region, and so to a country:

| Provider | Country |
|---|---|
| Amazon Bedrock | The region (for example `eu-central-1`: Germany). Cross-region inference profiles are recognised from the model ID: `eu.` uses the EU-27 average, `us.` the United States, `global.` the world average |
| Azure OpenAI / Azure AI Foundry | Regional deployment: the region's country. Data Zone EU: the EU-27 average. Data Zone US: the United States. Global: the world average. Each labelled |
| Google Vertex AI | The region; the `eu` multi-region uses the EU-27 average |
| OpenAI, Anthropic, Mistral and Google Gemini APIs | EcoLogits' provider default (for example the United States for OpenAI and Anthropic, Sweden for Mistral), labelled as a default |
| Local / on-premises | `installation.country` from the profile. Not set: the EU-27 average, with a warning in Settings and on the Sustainability page |
| Any other provider (`other`), for example Groq or another OpenAI-compatible API | The `country` set on the deployment: an ISO code, `EU27`, or `WORLD` when the provider does not say where it runs. Any deployment can set `country` to override its provider's default |

The region table is `backend/app/sustainability/data/regions.yaml`; a profile can add regions.

## 3. Configuration

| Setting | Meaning |
|---|---|
| `SUSTAINABILITY_ENABLED` | `true` by default |
| `SUSTAINABILITY_PROFILE` | The profile file, by default `/srv/profiles/default.yaml`. The `profiles/` folder is mounted into the gateway, so a profile can be edited without rebuilding |
| `ELECTRICITYMAPS_API_KEY` | Optional, for hourly grid values |

Two profiles are included:

- `profiles/default.yaml`: generic defaults. Bedrock in `eu-central-1`, local models recognised by name (`ollama/...`, `name:7b`), Anthropic and OpenAI APIs by protocol. Set `installation.country`.
- `profiles/example-azure-onprem.yaml`: an example with Azure regional, Data Zone EU and Global deployments, GPU and CPU servers on premises, a company-provided emission factor and a company-provided energy figure. Every value in it is an example.

For an installation-specific profile, create `profiles/local.yaml` (ignored by git) and set `SUSTAINABILITY_PROFILE=/srv/profiles/local.yaml`. A profile has `installation` (country, CPU server power, power sampler URL), `grid` (hourly on or off, company factors, Electricity Maps zone codes for countries split into several zones), `deployments` (first match wins; match by model name patterns, API protocol or tool), and optional extra `regions` and open-weight `models`. The gateway checks the profile at start; errors are shown in Settings and on the Sustainability page, and no figures are calculated until it loads.

### Measured energy on your own servers

```bash
docker compose -f docker-compose.yml -f docker-compose.local-llm.yml -f docker-compose.gpu.yml up -d
```

starts the energy reader (`power-sampler` service) next to Ollama: GPU through NVML, CPU and RAM through CodeCarbon. Set `installation.power_sampler_url: http://power-sampler:9100` and `hardware: gpu` (or `cpu` for a CPU-only server) on the local deployment. Check it with `docker compose exec power-sampler python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:9100/healthz').read())"`: it lists the GPUs (or why NVML is not available) and says how CPU power is obtained (`cpu_method`: measured with RAPL, or estimated by CodeCarbon). There is no simulated mode. A local request is first recorded with an estimate and replaced by the reading about a minute later, once overlapping requests are known. If the reader cannot be reached, the estimate stays, marked as waiting for a reading.

**Measured CPU power needs readable RAPL counters.** Most Linux kernels let only root read `/sys/class/powercap/intel-rapl/.../energy_uj`. On a dedicated model server, run the reader as root (`user: "0"` on the service); otherwise CodeCarbon estimates CPU power and the figures say so. Cloud VMs usually do not expose RAPL at all.

### Data-centre overhead (PUE)

`installation.pue` (between 1.0 and 3.0; typical data centres 1.1 to 1.6) multiplies the energy of the installation's own servers: measured figures and CPU-only estimates. EcoLogits estimates keep EcoLogits' own PUE per provider. Not set: 1.0, with the warning "PUE not set" in Settings and on the Sustainability page, and such requests are left out of the model comparison.

### Hardware manufacturing of your own servers

Spread over the hardware's lifetime by how long a request used it, the same approach EcoLogits applies to cloud requests. Defaults are EcoLogits' hardware model (`ecologits.impacts.llm`, version pinned): 273 kg CO₂e per GPU, 5,700 kg CO₂e per 8-GPU server, a 3-year lifetime, which is 37.5 g CO₂e per GPU-hour. A request's GPU-hours are its share of the GPU's busy time (split like the energy) times the number of GPUs. A CPU-only server has no default: set `installation.embodied.cpu_server_kgco2e` from the vendor's product carbon footprint, with `cpu_source`; without it, manufacturing is not included for CPU-only requests and they carry the warning `embodied-not-included`. Replacing EcoLogits' GPU values needs a `source`. Always labelled as an estimate (`embodied_method`).

### Market-based CO₂e

`grid.market_factors` lists company-provided factors from electricity contracts (supplier mix, guarantees of origin, power purchase agreements) per `provider`, optionally per `region` or `zone`. Where one matches, the request gets a second figure, `co2e_market_kg`, shown next to the location-based one and labelled. The location-based figure stays the main one. CSRD (ESRS E1) asks for both for Scope 2.

### Footprint of the governance platform

The `platform-meter` service in `docker-compose.yml` (the same image as the energy reader) reads the host running Conformance with CodeCarbon. Every five minutes the gateway stores one period: CPU, RAM (and GPU, if any) energy of the whole host, times the PUE, times the installation country's grid factor (`platform_footprint` table). It is shown as "Footprint of this governance platform" and never added to request figures. If models run on the same host, the period includes their work too. Set `installation.platform_meter_url` (the default profile uses `http://platform-meter:9100`).

## 4. Where to see them

- **Sustainability page**, written for readers without a technical background: three headline cards (energy, emissions, share of requests with a figure), each with one plain sentence and an everyday comparison (one person's electricity demand in the installation country, km in an average petrol car), with the conversion factor and its source in the tooltip; the four labels in words with a one-sentence explanation each; breakdowns by team, tool, model and AI use case as bars sorted by impact with the top 3 highlighted (and the table on request); a comparison of CO₂e per 1,000 requests across models whose figures include the same parts; the platform's own footprint; the trend; why some requests have no figure; and the electricity mixes used. Ranges read "between X and Y". Technical terms (PUE, scopes, embodied, location-based) appear only behind an "i" tooltip, and every tooltip links to the explainer. Every bar and row opens the matching requests in Activity.
- **Where the numbers come from** (`/sustainability/explained`): a five-minute read with one diagram, every data source with what it provides, how often it updates and how reliable it is, two worked examples (one cloud, one local) calculated step by step from requests stored in this installation, the four labels, what is not included, how the figures fit company reporting, and how to check a figure.
- **Methodology page:** methods, the yearly factors with source and year, this installation's deployments, provider defaults, the open-model sizes with links, and the reporting notes.
- **Overview:** an energy and emissions strip.
- **Activity:** each request shows its figure, method, grid factor, where it ran and notes. Activity can be filtered by model, team, energy-figure method and grid zone.
- **AI inventory:** a use case shows the CO₂e of its linked tool over the last 30 days.
- **Export:** CSV or JSON, one row per request, with the method, EcoLogits version, model size source, grid factor with source and year, zone and how it was chosen.
- **OpenLIT:** each trace carries `conformance.impact_method`, `conformance.impact_zone`, `conformance.energy_kwh_min/max`, `conformance.co2e_kg_min/max`, `conformance.grid_gco2e_per_kwh`, `conformance.grid_source` and `conformance.co2e_basis` (`location-based`). The trace holds the figure known when the request ended; a later GPU measurement updates the console, not the trace.

## 5. Climate reporting

The figures are activity data with a stated method, for an organisation's sustainability team to use. In the terms of the CSRD climate standard (ESRS E1):

- Electricity used by servers the organisation runs is **Scope 2**.
- AI services bought from cloud providers are purchased services, **Scope 3** (category 1).
- The figures are **location-based**. A market-based Scope 2 figure needs the organisation's own energy contracts and is not calculated here.

Conformance does not determine reporting obligations and does not claim compliance. Whether and when an organisation reports under the CSRD depends on the thresholds in force.

**EU AI Act.** The duty to document a model's energy consumption (Article 53 with Annex XI) applies to providers of general-purpose AI models, not to organisations that deploy them. Publishing these figures is voluntary transparency.

## 6. Verifying a figure

Every figure can be recalculated from the export alone:

1. Export the CSV from the Sustainability page and pick a row.
2. Electricity CO₂e = `energy_kwh` × `grid_gco2e_per_kwh` / 1000, for the low and the high value.
3. Total CO₂e = electricity CO₂e + `co2e_embodied_kg`.
4. For the installation's own servers: `energy_kwh` = (`energy_gpu_kwh` + `energy_cpu_kwh` + `energy_ram_kwh`) × `pue`, and each part says how it was obtained (`gpu_energy_method`, `cpu_energy_method`, `ram_energy_method`).
5. Where a market-based factor applies: `co2e_market_kg` = `energy_kwh` × `market_gco2e_per_kwh` / 1000 + `co2e_embodied_kg`.
6. For an estimated row, the energy can be recomputed with EcoLogits at the version in `ecologits_version`, from the model size at `size_source` (or the EcoLogits model in `model_key`) and `output_tokens`.

This check was run on the live installation: the stored energy and CO₂e of a request matched an independent EcoLogits calculation and the calculation by hand exactly.

## 7. Licences and wording

| Part | Licence | Use |
|---|---|---|
| EcoLogits | Mozilla Public License 2.0 | Used unmodified as a library; commercial use permitted |
| Grid factors, Ember via Our World in Data | CC BY 4.0 | Commercial use permitted with attribution, which the console, the exports and `THIRD_PARTY_NOTICES.md` carry |
| Model sizes | Facts from public model cards | Cited with their link |
| Electricity Maps (optional) | Free plan for personal and test use | Commercial use needs a paid licence; off unless a key is configured |
| CodeCarbon | MIT | Used unmodified in the energy reader image; no data is sent anywhere (offline tracker) |
| Everyday comparisons: car factor (UK DESNZ 2022) and electricity demand per person (Ember 2026), both via Our World in Data | CC BY 4.0 (Our World in Data); UK Government data under the Open Government Licence | Cited in the tooltip and on the explainer page; `scripts/equivalents-from-owid.py` rebuilds them |

Suggested wording for internal and sustainability reporting: "Estimated location-based greenhouse-gas emissions of our AI use, calculated with EcoLogits and Ember grid data." Avoid presenting the figures as audited, exact or as evidence for public claims such as "carbon neutral": public environmental claims in the EU need a stronger basis. Have external use of the figures approved by the sustainability or legal team.

## 8. Limits

- For closed models (Claude, GPT), the model size is not published: EcoLogits uses a range, so the low and high values can differ by a factor of two or more.
- EcoLogits models the generation of output tokens; input tokens do not change the estimate yet.
- Measured figures cover the GPU board (NVML), the CPU (RAPL where readable, otherwise CodeCarbon's estimate) and memory (always CodeCarbon's estimate); cooling and power supply enter through the PUE you set. Other parts of the server (disks, network, fans) are not read.
- Hardware manufacturing of your own servers uses EcoLogits' generic GPU and server data unless you set your own; it is an estimate.
- The everyday comparisons give a sense of scale only: the electricity figure is total demand per person (homes, businesses and industry), not a household's use.
- Grid factors are national averages per year, or per hour with Electricity Maps; the actual supply of a data centre can differ.
- Providers can route requests between data centres; the profile records the configured region, not a provider's internal routing.
- Water figures are estimates and use world averages where EcoLogits has no country data (marked per request).
- Requests recorded before sustainability was enabled have no figures until the history is recalculated.

## 9. Operations

- **Recalculate history** after an EcoLogits update, a profile change or new factors: Settings, Sustainability, "Recalculate history" (administrators), or `docker compose exec gateway python -m app.cli sustainability-recompute [--since 2026-01-01]`. Each run is recorded in the audit log with the number of requests, the EcoLogits version and the profile.
- The calculation runs in the recorder's background worker, never on the request path.
- Retention removes impact figures together with their requests.
- **Screenshots** of the pages from a running installation: `scripts/screenshots-sustainability.py` (instructions at the top of the file) writes them to `docs/screenshots/sustainability/`.
