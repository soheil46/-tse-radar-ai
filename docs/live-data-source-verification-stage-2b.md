# Stage 2B: Expanded Live Data-Source Investigation

## Scope

Stage 2B performs read-only, single-attempt network and HTTP probes from a GitHub-hosted runner.
It does not authenticate, solve or bypass CAPTCHA, use cookies or tokens, implement provider
adapters, alter storage, or infer a data contract from a single response.

## Explicit candidate allowlist

| Provider | Purpose | URL | Support status |
|---|---|---|---|
| TSETMC | CDN instrument search | `https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/%D9%81%D9%88%D9%84%D8%A7%D8%AF` | Community-visible candidate |
| TSETMC | CDN market watch | `https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch` | Community-visible candidate |
| TSETMC | Legacy market watch | `https://www.tsetmc.com/tsev2/data/MarketWatchInit.aspx?h=0&r=0` | Community-visible candidate |
| TSETMC | Legacy historical CSV | `https://www.tsetmc.com/tsev2/chart/data/Financial.aspx?i=46348559193224090&t=ph&a=1` | Community-visible candidate |
| TSETMC | CDN historical-price list | `https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/46348559193224090/5` | Community-visible candidate |
| TSE | Public date index | `https://tse.ir/archive/IndicesArchiveDate.json` | Community-visible candidate |
| Codal | Public search interface | `https://search.codal.ir/` | Public-site candidate |
| Codal | Public search API | `https://search.codal.ir/api/search/v2/q?PageNumber=1&PageSize=10` | Community-visible read-only endpoint |

The allowlist and the `TsePublicV2 SOAP/WSDL` exclusion are maintained in
`src/tse_radar/verification/live_probe.py`. The paid TsetmcPublicV2 candidate is not requested:
community references describe it as paid, but licensing and legitimacy remain unverified.

## Recorded network phases

Each attempt records:

- DNS resolution and resolved addresses.
- TCP connection to every resolved address on port 443.
- TLS handshake, negotiated TLS version/cipher, and peer certificate subject where available.
- HTTP status, content type, content length/captured bytes, bounded sanitized sample, and latency.
- Classification as DNS, TCP, TLS, HTTP, rate-limit, WAF/access, server-error, empty-success,
  or network/HTTP timeout.

Responses are limited to 256 KiB and samples are limited to 500 characters. Authorization,
cookie, token, secret, and API-key headers are omitted. Email addresses, bearer tokens,
credential-like fields, and CAPTCHA-like values in samples are redacted.

## Access and safety limits

The workflow is manual, makes one attempt per URL, uses an eight-second timeout per operation,
and sends only GET requests with an identifying user agent. It does not create accounts, use
credentials, process authentication challenges, bypass CAPTCHA or access controls, or retry
HTTP 429 responses.
