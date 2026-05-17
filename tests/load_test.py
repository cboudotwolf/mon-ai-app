"""
Load test script for mon-ai-app endpoints.
Run: python -m tests.load_test --base-url http://localhost:8000 --concurrency 50 --duration 30
Requires: pip install aiohttp
"""
import asyncio
import time
import argparse
import statistics
from typing import Any
from dataclasses import dataclass, field
import aiohttp


@dataclass
class LoadTestResult:
    total_requests: int = 0
    successful: int = 0
    failed: int = 0
    latencies: list[float] = field(default_factory=list)

    @property
    def p50(self) -> float:
        if not self.latencies:
            return 0.0
        return statistics.median(self.latencies)

    @property
    def p95(self) -> float:
        if not self.latencies:
            return 0.0
        sorted_lat = sorted(self.latencies)
        idx = int(len(sorted_lat) * 0.95)
        return sorted_lat[min(idx, len(sorted_lat) - 1)]

    @property
    def p99(self) -> float:
        if not self.latencies:
            return 0.0
        sorted_lat = sorted(self.latencies)
        idx = int(len(sorted_lat) * 0.99)
        return sorted_lat[min(idx, len(sorted_lat) - 1)]

    @property
    def rps(self) -> float:
        if not self.latencies:
            return 0.0
        return self.total_requests / max(sum(self.latencies) / 1000, 0.001)


async def worker(
    session: aiohttp.ClientSession,
    base_url: str,
    endpoint: str,
    result: LoadTestResult,
    duration: float,
) -> None:
    start = time.monotonic()
    url = f"{base_url}{endpoint}"

    while time.monotonic() - start < duration:
        try:
            req_start = time.monotonic()
            async with session.get(url) as resp:
                await resp.read()
                latency_ms = (time.monotonic() - req_start) * 1000
                result.total_requests += 1
                result.latencies.append(latency_ms)
                if resp.status < 400:
                    result.successful += 1
                else:
                    result.failed += 1
        except Exception:
            result.total_requests += 1
            result.failed += 1


async def run_load_test(
    base_url: str,
    concurrency: int,
    duration: float,
    endpoints: list[str],
) -> dict[str, LoadTestResult]:
    results: dict[str, LoadTestResult] = {}

    async with aiohttp.ClientSession() as session:
        tasks = []
        for endpoint in endpoints:
            results[endpoint] = LoadTestResult()
            for _ in range(concurrency):
                tasks.append(
                    worker(session, base_url, endpoint, results[endpoint], duration)
                )

        print(f"Running load test: {concurrency} workers, {duration}s, {len(endpoints)} endpoints")
        print(f"Target: {base_url}")
        print("-" * 60)

        await asyncio.gather(*tasks)

    return results


def print_report(results: dict[str, LoadTestResult]) -> None:
    print(f"\n{'Endpoint':<40} {'Reqs':>8} {'OK':>6} {'Fail':>6} {'P50':>8} {'P95':>8} {'P99':>8} {'RPS':>8}")
    print("-" * 100)
    for endpoint, r in results.items():
        print(
            f"{endpoint:<40} {r.total_requests:>8} {r.successful:>6} {r.failed:>6} "
            f"{r.p50:>7.0f}ms {r.p95:>7.0f}ms {r.p99:>7.0f}ms {r.rps:>7.1f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Load test mon-ai-app")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--duration", type=int, default=30)
    args = parser.parse_args()

    endpoints = [
        "/api/v1/",
        "/api/v1/health",
        "/api/v1/search?q=test",
        "/api/v1/search?q=benchmark",
        "/metrics",
    ]

    results = asyncio.run(run_load_test(args.base_url, args.concurrency, args.duration, endpoints))
    print_report(results)

    # Check targets
    search_result = results.get("/api/v1/search?q=test")
    if search_result:
        print(f"\nSearch P95: {search_result.p95:.0f}ms (target: <100ms)")
        if search_result.p95 > 100:
            print("WARNING: P95 exceeds target!")
        else:
            print("OK: P95 within target")


if __name__ == "__main__":
    main()
