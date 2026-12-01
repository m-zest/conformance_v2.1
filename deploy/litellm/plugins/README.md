# Conformance router as a LiteLLM plugin

For a bank that already runs a LiteLLM proxy: our difficulty router plugs into LiteLLM's own
complexity router (`auto_router/complexity_router`, LiteLLM 1.94 and later) as a custom classifier.
No second gateway is needed.

| File | What it is |
|---|---|
| `conformance_router.py` | The plugin. Standard library only. Loads `router.json`, computes the class probabilities, applies τ, returns a LiteLLM tier |
| `config.conformance-plugin.example.yaml` | Example proxy config: one `conformance-router` model, three tier deployments (placeholders, not run live) |

## Use it

1. Put `conformance_router.py`, the proxy config and a trained `router.json`
   (`eval/reports/latest-router-scope/router.json`, trained on the scope label) in the same folder.
2. Add the `conformance-router` entry from the example to the proxy's `model_list` and point its
   `tiers` at the bank's deployments.
3. Clients call `model: conformance-router`.

Settings: `CONFORMANCE_ROUTER_MODEL` (path to `router.json`), `CONFORMANCE_ROUTER_TAU` (overrides τ).
A request can pass its task type in metadata `conformance_task_type`.

## Mapping and safety

- Classes map to LiteLLM tiers: light to `SIMPLE`, medium to `MEDIUM`, heavy to `COMPLEX`.
- If the plugin fails, times out (200 ms in the example) or declines, LiteLLM sends the request to
  `default_model`, set to the strongest tier, so a fault never lowers quality.
- LiteLLM records only the chosen tier. The plugin logs the class probabilities and τ (logger
  `conformance.router`).

## Checked

- `eval/tests/test_litellm_plugin.py`: the plugin's features, probabilities and class equal the
  evaluated router's.
- With the LiteLLM 1.109.1 package (no proxy, mock responses, no network): the plugin resolves from the
  dotted path next to the config, passes LiteLLM's `ClassifierPlugin` check, the example config
  validates, and `Router.acompletion(model="conformance-router")` reaches the tier the plugin chose.
- Not yet run: inside a running LiteLLM proxy with real Azure deployments.

## Licence

In LiteLLM 1.109.1, `classifier_type: custom` with the built-in tier names is not one of the
auto-router capabilities metered by a LiteLLM licence (those are `heuristic_v2`, `capability`,
`llm_v2`, and operator-defined `tier_definitions` or classifier prompts).
