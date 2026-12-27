# Stage 2A: Live Data Source Verification

**Result: blocked; no endpoint was verified.** On 2026-12-27, live requests from this
environment could not resolve the provider hosts. There was no HTTP response to inspect. The
URLs below are probe candidates only, not claims that these interfaces are valid, complete, or
official. No live adapters or endpoint guesses were added.

## Recorded requests

All requests used `GET` with these headers:

```text
User-Agent: Mozilla/5.0 (compatible; Stage2A-EndpointVerification/1.0)
Accept: application/json, text/plain, */*
```

The initial requests used a 25-second client timeout at approximately 2026-12-27 14:24:40 UTC.
Each candidate was then requested twice, with a 10-second client timeout, at approximately
2026-12-27 14:25:14 UTC. All six repeat attempts failed in 0.000–0.015 seconds with
`URLError(gaierror(-5, 'No address associated with hostname'))`. A browser GET to the first
TSETMC URL separately failed with `net::ERR_NAME_NOT_RESOLVED`.

| Provider / probe purpose | Exact URL | HTTP result |
| --- | --- | --- |
| TSETMC instrument search | `https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/1` | No HTTP status or content type; DNS resolution failed |
| TSETMC market watch | `https://www.tsetmc.com/tsev2/data/MarketWatchInit.aspx` | No HTTP status or content type; DNS resolution failed |
| Codal recent disclosure search | `https://search.codal.ir/api/search/v2/q?PageNumber=1&PageSize=10` | No HTTP status or content type; DNS resolution failed |

The full machine-readable record, including per-attempt timestamps, timeout values, headers,
and errors, is in `tests/fixtures/live_endpoint_verification_stage2a.json`. The fixture records
failed live requests; it contains no fabricated provider responses.

## Verification outcomes

- **TSETMC complete active universe:** unverified. Neither probe returned data. We cannot
  establish Bourse/Farabourse coverage, instrument-type coverage, pagination, a total count, or
  that any result is the complete active universe.
- **Identifiers:** `InsCode` and `ISIN` were not observed in a response and are not confirmed as
  present, stable, or unique by these probes.
- **Codal recent search:** unverified. No response structure, pagination behavior, or result
  count could be observed.
- **Codal company-specific filing retrieval:** unverified and not probed. Without a verified
  search response or a confirmed company identifier/query contract, selecting a retrieval URL
  would be a guess.
- **Rate limits, timeouts, retries:** server-side behavior could not be tested because the
  requests did not reach the hosts. Two direct attempts per candidate failed at DNS resolution;
  no request retry policy exists in the provider scaffolds. The configured client timeouts did
  not expire, so timeout behavior remains untested. Rate-limit status is unknown.
- **Sample response structure and retrieval time:** no response body or server retrieval time
  exists. Client-side failure durations are recorded in the fixture and are not endpoint latency.

**Next verification prerequisite:** run these probes from an environment with working DNS and
network access to the provider hosts. Do not build collectors or infer endpoint behavior from
these failed attempts.

## GitHub-hosted probe workflow

The manually triggered workflow at `.github/workflows/stage-2a-live-probes.yml` runs only
read-only GET requests to the three candidates above from `ubuntu-latest`. It records DNS and
connection outcomes, HTTP status and non-sensitive response headers, content type, bounded response
size/sample, structure candidates, timestamps, and durations. Each URL gets at most two attempts
with a 20-second request timeout. The workflow uploads `results.json` and `report.md` as the
`stage-2a-live-probe-results` artifact; inspect the run's artifact to review actual network
observations.

Parser tests use clearly labeled **synthetic** fixtures and do not claim to represent provider
responses. A live response may suggest pagination fields or instrument identifiers, but this alone
does not validate their semantics or prove complete TSETMC universe coverage. The TSETMC and Codal
provider adapters remain intentionally unimplemented pending evidence.
