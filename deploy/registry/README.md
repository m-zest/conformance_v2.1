# Model registry: which model may take which class

The router predicts a class for each request: light, medium or heavy. The registry turns the class into
a model. It is a configuration file per installation; changing it needs no code change. OTP decides
which model may take which class.

| File | What it is |
|---|---|
| `registry.otp.yaml` | OTP's seven models: GPT-5.6 Luna, Terra and Sol, GPT-6.1 (Azure AI Foundry) and the local 27B, 180B and 320B models |
| `registry.otp.cloud.yaml` | Cloud-only scenario: the four Azure AI Foundry GPT models, no local models |
| `registry.bedrock.yaml` | Our development models on Amazon Bedrock |

## The rule

For a predicted class, the registry takes every available model allowed for that class and picks the
cheapest, priced at `reference_tokens` (input and output tokens of a typical request). Without prices
for every candidate, it picks the lowest `order`.

## `serves`: which classes a model may take

```yaml
  - alias: otp-gpt-6.1
    serves: heavy              # one class: heavy and every lighter class (heavy, medium, light)

  - alias: otp-local-180b
    serves: [light, medium]    # a list: exactly these classes, nothing else

  - alias: otp-gpt-5.6-sol
    serves: [heavy]            # only heavy requests
```

- **One class** means that class and every lighter one: a model trusted with heavy work may also take
  light work, if it is the cheapest.
- **A list** names the classes exactly. Use it to keep a model out of a class: for example, to keep
  light requests off the most expensive model, or to keep heavy requests off a local model.
- Every class must have at least one available model; the registry refuses to load otherwise.
- `available: false` takes a model out without deleting it.

## Prices

`input_per_mtok` and `output_per_mtok` are per 1M tokens, in the file's `currency`. Every token is
billed; reasoning tokens are output tokens. `price_source` says where each price comes from.

In the OTP files the GPT models carry public Azure AI Foundry list prices (Standard, Data Zone EU,
Sweden Central, EUR). The local models have no public price, so each is priced as the Foundry model
with the closest parameter count. **This is an assumption**, marked `ASSUMPTION` in `price_source`:
27B as Codestral, 180B as gpt-oss-120b, 320B as Llama 4 Maverick.

At these prices the registry with local models sends light and medium to the local 180B and heavy to
the local 320B; the cloud-only registry sends light to GPT-5.6 Luna and medium and heavy to GPT-6.1 Sol
(cheaper per token than GPT-5.6 Terra and Sol). `make otp-run` reports both scenarios.

## Changing it for OTP

1. Set `serves` for each model as OTP decides.
2. Replace a local model's assumed price when OTP names a comparable model or a cost.
3. Check: `cd backend && python -c "from app.routing import registry as r; x = r.load('../deploy/registry/registry.otp.yaml'); print(x.public()['routes'])"`
