# Sustainability

Conformance records the energy use and greenhouse-gas emissions (CO₂e) of every AI request that passes through the gateway, and shows them by tool, team, model and AI use case. Nothing is filled in by guessing: every figure carries the method behind it, and requests that cannot be assessed are counted and shown as gaps.

A plain-language explanation for colleagues and auditors is in [SUSTAINABILITY_EXPLAINED.txt](SUSTAINABILITY_EXPLAINED.txt).

Contents: [1. What the figures are](#1-what-the-figures-are) · [2. Methods](#2-methods) · [3. Configuration](#3-configuration) · [4. Where to see them](#4-where-to-see-them) · [5. Climate reporting](#5-climate-reporting) · [6. Verifying a figure](#6-verifying-a-figure) · [7. Licences and wording](#7-licences-and-wording) · [8. Limits](#8-limits) · [9. Operations](#9-operations)

## 1. What the figures are

For each request: energy (kWh), CO₂e (kg) split into electricity and hardware manufacturing, water (litres), abiotic resource depletion and primary energy, each as a low and a high value where the method gives a range.

**Location-based.** CO₂e from electricity is the request's energy times the average emission factor of the grid where the model runs. Market-based figures (green-energy contracts, guarantees of origin, certificates) are not included. The console and every export say so.

**Energy includes data-centre overhead** (PUE) for estimated figures.

## 2. Methods

| Method | Applies to | How |
|---|---|---|
| **Measured** | Local models on an NVIDIA GPU with the power sampler running | GPU board power is read ten times a second through NVML and integrated over the request. When requests overlap on the GPU, each moment's energy is split between the requests running in it by time overlap times output tokens; idle time is attributed to nobody. Hardware manufacturing is not included |
| **Estimated** | Cloud models; local models without a power reading; CPU-only local inference | [EcoLogits](https://ecologits.ai) (MPL-2.0, version pinned in `backend/requirements.txt`) for models it lists: a life-cycle method that estimates GPU and server energy from the model's size and the generated tokens, plus a share of hardware manufacturing. For open-weight models EcoLogits does not list, its own formula with the size published on the model card (`backend/app/sustainability/data/models.yaml`, each entry with its link). CPU-only local inference: the request's duration times the server power set in the profile |
| **Company-provided** | Deployments or countries where the installation supplies its own figure | Energy per 1,000 output tokens for a deployment, or an emission factor for a country, from the profile, with the source given there |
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

### Measured energy on a GPU

```bash
docker compose -f docker-compose.yml -f docker-compose.local-llm.yml -f docker-compose.gpu.yml up -d
```

starts the `power-sampler` service next to Ollama. Set `installation.power_sampler_url: http://power-sampler:9100` and `hardware: gpu` on the local deployment. Check it with `docker compose exec power-sampler python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:9100/healthz').read())"`: it lists the GPUs, or says why NVML is not available. There is no simulated mode. A local GPU request is first recorded with an estimate and replaced by the measurement about a minute later, once overlapping requests are known. If the sampler cannot be reached, the estimate stays, marked as waiting for a reading.

## 4. Where to see them

- **Sustainability page:** totals as ranges, trend with the low and high estimate, method mix, coverage, breakdown by tool, team, model and AI use case with CO₂e per 1,000 requests, grid factors in use, and coverage gaps. Every row opens the matching requests in Activity.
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
4. For an estimated row, the energy can be recomputed with EcoLogits at the version in `ecologits_version`, from the model size at `size_source` (or the EcoLogits model in `model_key`) and `output_tokens`.

This check was run on the live installation: the stored energy and CO₂e of a request matched an independent EcoLogits calculation and the calculation by hand exactly.

## 7. Licences and wording

| Part | Licence | Use |
|---|---|---|
| EcoLogits | Mozilla Public License 2.0 | Used unmodified as a library; commercial use permitted |
| Grid factors, Ember via Our World in Data | CC BY 4.0 | Commercial use permitted with attribution, which the console, the exports and `THIRD_PARTY_NOTICES.md` carry |
| Model sizes | Facts from public model cards | Cited with their link |
| Electricity Maps (optional) | Free plan for personal and test use | Commercial use needs a paid licence; off unless a key is configured |

Suggested wording for internal and sustainability reporting: "Estimated location-based greenhouse-gas emissions of our AI use, calculated with EcoLogits and Ember grid data." Avoid presenting the figures as audited, exact or as evidence for public claims such as "carbon neutral": public environmental claims in the EU need a stronger basis. Have external use of the figures approved by the sustainability or legal team.

## 8. Limits

- For closed models (Claude, GPT), the model size is not published: EcoLogits uses a range, so the low and high values can differ by a factor of two or more.
- EcoLogits models the generation of output tokens; input tokens do not change the estimate yet.
- Measured figures cover the GPU board only, not the CPU, memory, cooling or hardware manufacturing.
- Grid factors are national averages per year, or per hour with Electricity Maps; the actual supply of a data centre can differ.
- Providers can route requests between data centres; the profile records the configured region, not a provider's internal routing.
- Water figures are estimates and use world averages where EcoLogits has no country data (marked per request).
- Requests recorded before sustainability was enabled have no figures until the history is recalculated.

## 9. Operations

- **Recalculate history** after an EcoLogits update, a profile change or new factors: Settings, Sustainability, "Recalculate history" (administrators), or `docker compose exec gateway python -m app.cli sustainability-recompute [--since 2026-01-01]`. Each run is recorded in the audit log with the number of requests, the EcoLogits version and the profile.
- The calculation runs in the recorder's background worker, never on the request path.
- Retention removes impact figures together with their requests.
- **Screenshots** of the pages from a running installation: `scripts/screenshots-sustainability.py` (instructions at the top of the file) writes them to `docs/screenshots/sustainability/`.
