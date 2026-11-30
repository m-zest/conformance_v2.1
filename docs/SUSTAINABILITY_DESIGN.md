# Sustainability: design (phase 1)

Status: proposal for review on branch `feature/sustainability` (from `main`). Nothing here is built yet. After review it becomes `docs/SUSTAINABILITY.md` and the code below.

## 1. Goal and the one rule

Show the energy use and greenhouse-gas emissions of the AI traffic Conformance already records, broken down by tool, team, model and AI use case, in the console and in OpenLIT, in a form a sustainability team can put into its climate reporting.

**The rule: no invented numbers.** Every figure carries one of three methods, and the console shows it next to the number:

| Method | Meaning | Where it applies |
|---|---|---|
| **Measured** | Read from hardware sensors during the request | Local models on a GPU we run (Ollama with NVIDIA) |
| **Estimated** | Computed by a published, versioned method, shown as a range (low to high) | Cloud model calls (Bedrock, Azure, OpenAI, Anthropic); local models without a power sensor |
| **Provider-reported** | Taken from the cloud provider's own carbon report | Monthly account totals (AWS, Azure), imported, never mixed into per-request numbers |

A request whose impact cannot be estimated with a stated method is stored as **not estimable**, counted, and shown as a coverage gap. It is never filled with a guess.

## 2. What is real today and what each number is based on

| Input | Source | Real? |
|---|---|---|
| Requests, input and output tokens, model, provider, latency | `requests` table (gateway records it today) | Yes. Token counts are the provider's; when a provider sends none, Conformance already marks `usage_estimated`, and that flag carries over |
| Tool, team, user | `applications`, `users` | Yes |
| AI use case | `use_cases.app_id` links a use case to a tool | Yes, for tools that have a use case |
| Data-centre location | Per provider or model, set in configuration (for example Bedrock `eu-central-1` is Germany) | Yes, it is our own deployment setting |
| Model size | EcoLogits model repository, or the model card for open-weight models | Published for open models; a published range for closed models (see 3.1) |
| Grid carbon intensity | EcoLogits' annual average per country by default; hourly from Electricity Maps when a key is set | Annual: real but averaged. Hourly: real |
| GPU power of a local model | NVIDIA NVML on the GPU host | Yes, measured |

Observed tools (Microsoft 365 Copilot, GitHub Copilot) report interactions but not tokens or models, so their impact is **not estimable** and they are shown as such.

## 3. How each figure is computed

### 3.1 Cloud calls: EcoLogits

[EcoLogits](https://ecologits.ai) (MPL-2.0, version pinned, currently 0.12.0) estimates the energy and environmental impact of one generative AI request with a bottom-up life-cycle method: GPU and server energy for the generated tokens, the data centre's PUE, the grid's emission factor, and a share of the hardware's manufacturing impact. It returns **min and max** for:

- energy (kWh),
- greenhouse-gas emissions, GWP (kg CO₂e), split into usage (electricity) and embodied (hardware manufacturing),
- water (litres), abiotic resource depletion (kg Sb eq) and primary energy (MJ).

Inputs per request: the model, output tokens, measured latency and the data-centre zone (ISO country code). Checked with EcoLogits 0.12.0 for 1,000 input and 500 output tokens on Claude Sonnet 4.6 in Germany: 0.72 to 1.21 Wh, 0.27 to 0.43 g CO₂e. The same request in Sweden: 0.06 to 0.08 g CO₂e. EcoLogits flags Claude and GPT-4o with `model-arch-not-released` (the size is not public, so the range is wide), and the console shows that warning.

Three cases, decided per model:

1. **Model in the EcoLogits repository** (Claude, GPT-4o and GPT-4.1, Mistral, Gemini and others): `ecologits.estimations.text_impacts`.
2. **Open-weight model not in the repository, with a published size** (for example Qwen3 Coder 30B: 30.5B total, 3.3B active; gpt-oss-120b: 117B total, 5.1B active): EcoLogits' own formula `compute_llm_impacts` with the parameter counts from the model card. The counts and their source URLs are kept in `backend/app/sustainability/models.yaml`, so every number can be traced. Method label: *Estimated (EcoLogits method, size from model card)*.
3. **Anything else:** not estimable.

Input tokens do not affect EcoLogits estimates yet (it models generation only); the methodology page says so.

### 3.2 Local models on a GPU: measured

A small **power sampler** runs on the GPU host next to Ollama: it reads GPU power through NVML ten times a second and keeps a short ring buffer. When a request to a local model finishes, the gateway asks for the energy between the request's start and end (the integral of power over time) and stores it as **Measured**. If requests overlap on the GPU, the energy of the overlap is shared between them in proportion to their output tokens; the methodology page states this.

The emissions of measured energy use the grid factor of the site's zone (for example Hungary). The embodied (hardware) share is not measured; it is added from EcoLogits as an estimate and labelled separately.

Local inference without a GPU sensor (CPU only) is **Estimated**: measured duration times the server's configured power draw (`SUSTAINABILITY_SERVER_WATTS`), labelled with that method.

### 3.3 Grid carbon intensity

- **Default:** EcoLogits' annual average emission factor per country, versioned with EcoLogits. Labelled *annual average*.
- **Optional, hourly:** with `ELECTRICITYMAPS_API_KEY`, the hourly carbon intensity of the zone at the request's time, cached per zone and hour, with source and timestamp stored. The usage part of the emissions is then energy times that intensity; the embodied part does not change. Note: the free Electricity Maps tier is for individual and development use; a bank needs a commercial licence.
- **Later:** ENTSO-E Transparency Platform (official EU data). It publishes generation per fuel type, not gCO₂/kWh, so the intensity has to be computed with emission factors per fuel. Planned as a second hourly source, not in the first build.

### 3.4 Provider-reported totals

AWS and Azure publish monthly carbon footprints per account. They are coarse and delayed, and do not separate AI use. They can be imported as a monthly figure for comparison, shown apart from the per-request numbers, and never added to them. Not in the first build.

## 4. Data model

A new table `request_impacts`, one row per request, so the `requests` table and the ledger stay unchanged and impacts can be recomputed when EcoLogits or the factors change:

| Column | Meaning |
|---|---|
| `request_id` | primary key, references `requests.id` |
| `method` | `measured`, `estimated`, `not_estimable` |
| `method_detail` | for example `ecologits 0.12.0`, `ecologits formula, model card`, `nvml`, `server watts` |
| `reason` | why not estimable (unknown model, no tokens, observed tool) |
| `zone` | data-centre country (ISO 3166-1 alpha-3) |
| `grid_source`, `grid_gco2_per_kwh`, `grid_time` | the emission factor used and where it came from |
| `energy_kwh_min`, `energy_kwh_max` | |
| `gwp_kg_min`, `gwp_kg_max` | total CO₂e |
| `gwp_usage_kg_min/max`, `gwp_embodied_kg_min/max` | the split |
| `water_l_min/max`, `adpe_kg_min/max`, `pe_mj_min/max` | the other criteria |
| `warnings` | EcoLogits warnings, for example `model-arch-not-released` |
| `tokens_estimated` | copied from `requests.usage_estimated` |
| `computed_at` | |

Measured rows have min equal to max for energy.

Impacts are computed in the recorder's worker, after the request row is written, so nothing is added to the request path. A command `python -m app.cli sustainability recompute [--since DATE]` fills or refreshes past requests, for example after an EcoLogits update. The existing additive migration creates the table.

## 5. API

| Endpoint | Returns |
|---|---|
| `GET /api/sustainability/summary?from&to` | totals (energy, CO₂e, water) as min and max, by method; coverage (share of requests and tokens with an estimate); trend per day or month |
| `GET /api/sustainability/breakdown?by=tool\|team\|model\|use_case&from&to` | the same per group, plus CO₂e per 1,000 requests and per million output tokens |
| `GET /api/sustainability/export.csv` and `.json` | one row per request: ids, tool, team, model, zone, tokens, method, every min and max, grid factor and source, EcoLogits version, warnings |
| `GET /api/sustainability/method` | the method text, versions and emission factors in use, for the methodology page and for auditors |

All behind the existing console login.

## 6. Console

**New page "Sustainability"** in the Monitor group, in the existing visual style:

1. Tiles: energy (kWh), CO₂e (kg), water (L) for the selected period, each as a range, with the method mix ("92% estimated, 8% measured, 3% of requests not estimable").
2. Trend chart: CO₂e per day or month, with the range as a band.
3. Breakdown tables by tool, team, model and AI use case, with a method badge per row.
4. CO₂e per 1,000 requests per model, so the effect of model choice is visible.
5. Grid intensity per zone in use (Germany, Sweden, Hungary), with source and whether it is annual or hourly.
6. Coverage panel: what is not estimable and why (observed tools without tokens, unknown models).
7. Export buttons (CSV, JSON) and a link to the methodology page.

**Overview:** one small ESG card: CO₂e this month as a range, energy, coverage, linking to the page.

**Request detail (Activity):** the request's energy and CO₂e with its method, zone and warnings.

**Methodology page:** what is measured and what is estimated, the EcoLogits version, the formulas, the emission factors, the model sizes and their sources, the limits, and how this maps to reporting (section 8).

## 7. Observability (OpenLIT)

Added to each request's span, next to the existing `conformance.*` attributes:

- `conformance.impact_method`, `conformance.impact_zone`
- `conformance.energy_kwh_min`, `conformance.energy_kwh_max`
- `conformance.co2e_kg_min`, `conformance.co2e_kg_max`
- `conformance.grid_gco2_per_kwh`, `conformance.grid_source`

Span attributes are written when the span ends, which happens in the recorder after the impact is computed, so they arrive with the trace.

## 8. EU reporting: what it supports and what it does not

- **CSRD / ESRS E1 (climate change):** the export gives the bank AI-related energy and emissions with a stated method. Electricity of servers the bank runs belongs in its Scope 2 accounting; cloud AI services are purchased services and belong in Scope 3 (category 1). Conformance supplies the activity data and the method; the bank's sustainability team decides how it enters the report. Whether and when OTP falls under the revised CSRD depends on the thresholds in force, which the team should confirm; Conformance does not claim compliance.
- **EU AI Act:** the duty to document energy consumption (Article 53 with Annex XI) applies to **providers** of general-purpose AI models, not to companies that use them. A bank using AI through Conformance is a deployer. The page presents this as **voluntary transparency**, in the spirit of the voluntary codes of conduct in Article 95, which mention environmental sustainability.
- No number is presented as audited. The export states the method, factors and versions so that an auditor can follow and repeat the calculation.

## 9. Later, on the routing branch

"CO₂e avoided against always using the large model", computed like the cost counterfactual the router already records: the impact of the chosen model minus the impact the large model would have had for the same tokens.

## 10. Tests

- EcoLogits path: a known model gives min not above max, and the expected order of magnitude; the zone changes CO₂e but not energy.
- Open-weight path: parameter counts from `models.yaml`; a missing source URL fails the test.
- Not estimable: unknown model, blocked request (no tokens), observed tool.
- Measured path: a fake power sampler; integration of power over time; overlap sharing by output tokens.
- Hourly grid: a fake Electricity Maps response; cache per zone and hour; fallback to the annual factor when the API fails, labelled as such.
- API: totals equal the sum of rows; breakdowns add up; export contains method, factors and versions.
- Telemetry: span attributes present.
- Recompute command: idempotent.

## 11. Build order

1. Calculation module, `models.yaml`, table, recorder hook, recompute command, tests.
2. API and export.
3. Console page, Overview card, request detail, methodology page; screenshots in light and dark theme.
4. OpenLIT attributes.
5. Hourly grid (Electricity Maps), then the GPU power sampler and its compose service.
6. `docs/SUSTAINABILITY.md`.

## 12. Open questions for you

1. **Zones:** which data-centre country for each provider in use? Proposed defaults: Bedrock `eu-central-1` Germany, Azure `swedencentral` Sweden, local models Hungary, OpenAI and Anthropic APIs: EcoLogits' provider default (labelled as such).
2. **Hourly grid:** start with annual averages only, or get an Electricity Maps key now?
3. **GPU sampler:** is there a GPU host to test on (the RTX 6000), or build it against a fake sampler first and test on the GPU later?
