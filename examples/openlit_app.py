"""An internal tool instrumented with the OpenLIT SDK that calls its model through the Conformance gateway.

The result in OpenLIT is one trace per request that contains both:
  - the application's own span, recorded by the OpenLIT SDK, and
  - the gateway's span inside it, with the policy decision (conformance.action,
    conformance.policy, findings) and the redacted prompt.

The two join because the request carries a W3C traceparent header. The OpenLIT SDK
records spans but does not add that header to the HTTP call, so this example adds
it with OpenTelemetry's standard propagator.

    pip install openlit openai
    python examples/openlit_app.py

Environment (defaults match the Docker stack on the same machine):
    GATEWAY_URL       http://localhost:8000/v1
    GATEWAY_KEY       gw_demo_internal_assistant_local_only
    OTLP_ENDPOINT     http://localhost:4318   (OpenLIT)
    MODEL             simulator-small
"""
import os

import openai
import openlit
from opentelemetry import propagate, trace

openlit.init(
    application_name="openlit-example-app",
    environment="demo",
    otlp_endpoint=os.getenv("OTLP_ENDPOINT", "http://localhost:4318"),
    capture_message_content=False,   # the gateway already exports the redacted prompt
)

client = openai.OpenAI(
    base_url=os.getenv("GATEWAY_URL", "http://localhost:8000/v1"),
    api_key=os.getenv("GATEWAY_KEY", "gw_demo_internal_assistant_local_only"),
)
tracer = trace.get_tracer("openlit-example-app")


def ask(question: str, user_email: str) -> str:
    with tracer.start_as_current_span("answer customer question"):
        headers = {"X-End-User": user_email}
        propagate.inject(headers)   # adds traceparent so the gateway joins this trace
        response = client.chat.completions.create(
            model=os.getenv("MODEL", "simulator-small"),
            messages=[{"role": "user", "content": question}],
            extra_headers=headers,
        )
        return response.choices[0].message.content


if __name__ == "__main__":
    answer = ask("Refund card 4539 1488 0343 6467 for our customer and draft a short apology.",
                 "elena.marchetti@meridian.example")
    print(answer[:300])
    trace.get_tracer_provider().force_flush()
    print("\nOpen Observability (http://localhost:3000), Traces, and filter by service openlit-example-app.")
