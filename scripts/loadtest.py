"""Small load test for the gateway.

Sends a mix of clean and sensitive chat requests with a fixed concurrency and reports
throughput, latency percentiles and the outcome counts. Run it against the simulator to
measure the gateway itself; against a real provider the provider's latency dominates.

    pip install httpx
    python scripts/loadtest.py --requests 500 --concurrency 20

Options:
    --gateway      http://localhost:8000
    --key          gateway key (default: the demo key)
    --model        model name sent upstream (default: simulator-small)
    --requests     total requests (default 500)
    --concurrency  requests in flight (default 20)
"""
import argparse
import asyncio
import statistics
import time
from collections import Counter

import httpx

PROMPTS = [
    "Summarise the main points of a good incident postmortem in three bullets.",
    "Draft a reply confirming the refund to card 4539 1488 0343 6467 for our customer.",
    "Explain the difference between a data controller and a data processor.",
    "Pay supplier invoice to IBAN DE89 3704 0044 0532 0130 00 and email anna@example.org.",
    "Write a Python function that retries an HTTP call with exponential backoff.",
]


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gateway", default="http://localhost:8000")
    parser.add_argument("--key", default="gw_demo_internal_assistant_local_only")
    parser.add_argument("--model", default="simulator-small")
    parser.add_argument("--requests", type=int, default=500)
    parser.add_argument("--concurrency", type=int, default=20)
    args = parser.parse_args()

    latencies: list[float] = []
    outcomes: Counter = Counter()
    queue: asyncio.Queue[int] = asyncio.Queue()
    for i in range(args.requests):
        queue.put_nowait(i)

    async with httpx.AsyncClient(base_url=args.gateway, timeout=60,
                                 limits=httpx.Limits(max_connections=args.concurrency)) as client:
        async def worker(n: int) -> None:
            while not queue.empty():
                i = queue.get_nowait()
                body = {"model": args.model, "messages": [{"role": "user", "content": PROMPTS[i % len(PROMPTS)]}]}
                headers = {"Authorization": f"Bearer {args.key}", "X-End-User": f"loadtest.user{n}@example.com",
                           "X-End-User-Team": "Load test"}
                started = time.perf_counter()
                try:
                    resp = await client.post("/v1/chat/completions", json=body, headers=headers)
                    outcomes[resp.headers.get("x-conformance-action", f"http {resp.status_code}")] += 1
                except httpx.HTTPError as exc:
                    outcomes[type(exc).__name__] += 1
                latencies.append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        await asyncio.gather(*(worker(n) for n in range(args.concurrency)))
        elapsed = time.perf_counter() - started

    latencies.sort()
    pct = lambda p: latencies[min(len(latencies) - 1, int(len(latencies) * p))]
    print(f"requests      {len(latencies)} in {elapsed:.1f} s, concurrency {args.concurrency}")
    print(f"throughput    {len(latencies) / elapsed:.1f} requests per second")
    print(f"latency ms    p50 {pct(0.50):.0f}   p95 {pct(0.95):.0f}   p99 {pct(0.99):.0f}   "
          f"mean {statistics.mean(latencies):.0f}")
    print(f"outcomes      {dict(outcomes)}")
    print("The gateway's own overhead per request is on the console's Overview page (Coverage panel).")


if __name__ == "__main__":
    asyncio.run(main())
