# Provider access status

Updated 2026-11-28. Default sources: Auto.ru, Drom, iSeeCars (US), Bobaedream (KR),
Kufar (BY), Auto.ge (GE) and Car Sensor (JP) public HTML;
Avito/Encar/mobile_de public pages through Python Playwright.

- Avito: public pages read with Python Playwright, independently of the Codex MCP
  plugin. Search uses public UI filters, a single results page (reloaded once after
  applying filters), and at most 8 detail pages with concurrency 2. No private-state
  extraction, login cookies, browser disguise, proxy rotation or challenge bypass.
  The browser permits only HTTPS Avito/Avito CDN requests and blocks other origins.
  Direct vehicle URL import and on-demand detail refresh use the same adapter.
  Visible values and descriptions are seller claims; unknown values remain unknown.
  Full DOM/session data are not persisted. Conditional discounts are not asking prices.
  HTTP 401/403/429/439 and visible challenges stop automatic retries. Unknown markup
  fails explicitly. Valid empty search pages may return no results.
  Browser access succeeded in an interactive local experiment on 2026-11-26, then
  another attempt returned HTTP 439. Backend runtime access is not guaranteed by
  that experiment. Unit/API tests use sanitized visible-page fixtures and fake transport.

- Auto.ru: normal unauthenticated HTTPS GET of public `/cars/.../all/` and direct
  `/cars/used/sale/.../` pages. JSON-LD prices/photos and visible vehicle-spec blocks
  are parsed; missing facts are retained as unknown. No private API, browser disguise,
  CAPTCHA bypass, login cookies or proxy rotation is used. One search page is fetched;
  range filters run locally, so results are not exhaustive. Public non-query paths
  were reviewed against robots.txt. HTTP clients use their library's default
  User-Agent; no application override is set. Browser clients retain their default too.
  https://auto.ru/robots.txt
  https://auto.ru/legal/terms_of_service/ru/index.html
  `country=RU` means seller marketplace, not independently verified vehicle location.
  HTTP errors, challenges and unknown markup fail explicitly; no synthetic fallback.
  Runtime MockProvider was removed; deterministic fixtures remain only in tests.
- Drom: public HTML search, direct link import and on-demand details. JSON-LD Car/Offer
  records and visible `data-ftid` vehicle blocks were inspected on 2026-11-26.
  HTML is decoded using the HTTP charset (observed `windows-1251`), with UTF-8
  as the default when the server omits it. Search/detail tests cover both encodings.
  One search page is fetched with local filtering; results are not exhaustive.
  Up to eight matching detail pages (concurrency two) supply the public
  `Объявление ID от DD.MM.YYYY` publication label, separate from the search
  promotion/update date. Unknown dates stay unknown on an ordinary detail error.
  Challenges stop queued reads and cancel remaining work. Dates are sorted before
  the source result limit; the worker allows 120 seconds for this bounded search.
  Only `auto.drom.ru` is fetched. Legacy city links are normalized to that host.
  Lexus CT/CT200h uses the `ct200h` route and one shared series filter. An unknown
  model route returning 404 falls back once to the manufacturer page with strict
  local model filtering. Permanent 4xx failures stop queue retries.
  HTTPS only, no redirects/environment proxies, 22-second per-page timeout and 3 MB
  per-response limit. No browser dependency, private API, login or challenge bypass.
  HTTP 401/403/429/439 and visible challenges stop automatic retries. Unknown markup
  fails explicitly; a recognized empty AggregateOffer can return an empty list.
  Prices, photos and facts remain unverified seller claims. Rounded displayed liters
  do not establish exact displacement. Descriptions mask phone numbers and email;
  full DOM, seller profiles and session state are not retained.
  Parser/provider/API tests use synthetic sanitized fixtures and mock HTTP transport.
  Parsing observed search/detail DOM fragments confirmed price, mileage, power, hybrid
  fuel, CVT, color and gallery extraction. Direct HTTP from the local
  runtime could not be verified because DNS/network access is restricted.
  Published material-use rules:
  https://www.drom.ru/about/reprint/


- mobile.de (`mobile_de`, alias `mobile.de`) uses the official Search API for searches
  and listing imports when the API is enabled and both credentials are configured.
  Otherwise it reads public pages with Playwright Chromium. Public JSON-LD Car/Vehicle/Product offers and explicit German
  technical-data labels are normalized; private application state is ignored. One
  search page and at most eight detail pages, concurrency two, are read. Source prices
  stay in EUR, dates remain unknown unless explicitly published, rounded liters never
  become exact cc. Phone/email in public descriptions are masked; seller profiles and
  contact fields are not retained. On 2026-11-26 a normal browser received HTTP 403;
  live search/detail compatibility could not be validated. Fixtures are explicitly
  synthetic Schema.org payloads, not observed mobile.de responses. No bypass/fallback
  API is attempted. A blocked site raises ProviderAccessRestricted and stops retries.
- mobile.de optional official Search API (`mobile`): HTTP Basic authentication, authorized API account required.
  https://services.mobile.de/docs/search-api.html
  https://services.mobile.de/manual/index.html
  Opt in with `ProviderRegistry(mobile_enabled=True, mobile_api_username=..., mobile_api_password=...)`.
  Credentials are constructor inputs or MOBILE_API_USERNAME/MOBILE_API_PASSWORD;
  MOBILE_API_ENABLED=true explicitly enables access. Credentials never come from listing URLs. Endpoint is fixed,
  redirects and environment proxies are disabled. Current adapter handles one page and
  post-filters make/model; it does not promise exhaustive results. Production validation
  against account-specific payloads and taxonomy remains required.
- AutoScout24: official listing creation API documentation is not evidence of unrestricted
  consumer-search access: https://listing-creation.api.autoscout24.com/docs
  Swiss API documentation is a separate market: https://developers.autoscout24.ch/api-docs/api-reference.html
  Adapter remains unavailable pending an authorized search agreement.
- Encar (`encar`, alias `encor`): normal Playwright Chromium reads public search cards
  and the user-opened vehicle-facts panel. No private API/state extraction, login,
  UA override, profile reuse or challenge bypass. Search for BMW X5 was observed on
  the public list route; other model taxonomies use local filtering. Korean manufacturer
  labels and a finite model catalogue are normalized. Unresolvable identities fail
  explicitly. Registration year is separate from publication time. Cash prices use
  the explicit KRW amount, and lease/rental advertisements are excluded. Only known
  metropolitan locality labels become cities; provinces remain regions. Photos are
  restricted to vehicle images on ci.encar.com. One search page plus at most eight
  matching details (concurrency two), 110 seconds overall, 3 MB selected DOM per page.
  Optional panel waits use specification rows, not a fixed visible modal title.
  An optional-panel timeout returns base facts with a partial-details marker.
  Navigation/browser errors on an individual detail page retain its search summary;
  access restrictions still stop the source. Known city/fuel/mileage survive partial reads.
  The parser processed 189 genuine BMW X5 result cards and a detail panel with 2993 cc
  on 2026-11-26. Backend browser access from the deployed container remains to be verified.
  Both new sources support direct URL import and on-demand detail refresh.
- Other named adapters remain unavailable until a permitted feed/API is integrated.

Test-only fixtures span DE, KR, AE, US and RU and are explicitly synthetic.
URL validation is a syntax guard, not a general-purpose safe fetcher. Proposal photos are fetched separately over HTTPS with a pinned public destination,
size limits and raster decoding; the LLM endpoint must be a trusted operator-selected host.

## Integration contracts

- `from app.domain.schemas import CarSearchFilters, CarListing, PriceCalculation`
- `await get_provider(source, mobile_api_username=..., mobile_api_password=...,
  mobile_enabled=False).search(filters)` returns `list[CarListing]`.
- Provider `get_listing(external_id)` returns a listing or raises `ProviderUnavailable`.
  Named adapters and `ListingProvider` are exported in their provider modules.
- `PricingEngine().calculate(listing_or_dict, mode="detailed")` returns a Pydantic
  calculation with `total_rub`, `lines`, `warnings`, `assumptions` and always
  `demonstration=True`. Modes: detailed, estimate, summary (compatibility alias).
  Monetary JSON values are decimal strings. All rates and fees are illustrative.
- `ProposalService(settings).render_pdf(listing, calculation, version=1)` returns bytes.
  `.render(..., filename="unique-id.pdf")` saves exclusively and returns a string path.
  `.render_html(...)` supports review without generating a PDF. Settings may instead
  be supplied as templates_path/storage_path/company_contact keyword arguments.
  WeasyPrint reads the prepared photo or local placeholder through an in-memory fetcher.
- `await SellerMessageService(settings).draft(listing, language)` returns text,
  never sends it. Languages: ru/en/de/ko. Missing credentials or compatible-client
  errors use local templates. `generate` aliases `draft`. Alternative trusted LLM
  hosts require explicit `LLM_ALLOWED_HOSTS` (comma-separated exact DNS names).
- Canonical listing fields are brand, source_url, engine_volume_cm3, power_hp,
  fuel_type, color, vin, description_original, description_ru; previous make/url/
  engine_cc/fuel/description spellings are accepted and exposed as properties.
- `published_at` is optional and distinct from `fetched_at` and `source_updated_at`.
  Default API/bot order is `newest`: last 30 days, older dates, then unknown/future
  dates, in descending publication order. Older results remain available even when
  recent results exist. Explicit budget/year/mileage/preferences sorting is retained.
  Date-only labels have day precision and are represented at UTC midnight.
- `city` is an optional source locality, displayed in API and bot listing cards.
  Drom uses each card's `bull_location` or the primary detail `city` block;
  Avito uses its visible location section; Auto.ru uses listing/seller place labels.
  mobile.de reads the explicit city in the public offer address; its optional API uses
  the seller address. Encar maps explicit metropolitan locality names, not provinces.
  Search-header regions,
  URL slugs and seller prose never supply a missing city. Unknown cities stay unknown.
- Filters accept brand/model/year_from/year_to/max_mileage_km/budget_rub/countries/
  fuel_type/engine_volume_cm3/power_hp/transmission/color/preferences. Budget is a
  RUB landed estimate under the same demo pricing policy, not source asking price.
  Explicit source-currency price filters remain available separately.
- Synthetic BMW X5 fixtures cover 2020/2022/2024 in DE/KR/AE/US/RU. Photos are
  deliberately empty; proposals render an embedded local illustration.
- `backend/tests/fixtures/mobile_search.json` is a synthetic structured API parser
  fixture matching the official new-JSON layout, not an observed live response.

Validation performed with Python 3.12 / Pydantic 2: scoped Ruff checks, in-memory
fixture checks for schema aliases, normalization, mock filtering, decimal totals,
missing-attribute warnings, unavailable adapters, HTTP MockTransport BasicAuth
search/detail, URL guards, all fallback languages, failing LLM fallback, HTML
escaping, PDF text extraction, and one-page PDF visual inspection.

Normalization completion: explicit EUR/€/USD/$/KRW/원/RUB/руб/₽ symbols, Korean
만원 multipliers, grouped km and explicit miles, kW to metric hp (1.3596216173),
RU/DE/KO colors, fuel and transmission, BMW brand and X5 model casing are shared
by listing and filter validation. Input dictionaries and original values are retained.
Currency conflicts raise errors; strict parse_decimal still rejects ambiguous locale
strings. Localized price parsing uses the explicitly supplied country for separators.

`PRICING_POLICY_JSON` optionally supplies a JSON object validated directly by
`PricingPolicy.model_validate_json`; explicit PricingEngine(policy=...) takes
precedence. Invalid configuration raises rather than silently using demo defaults.
Partial policy JSON is supported; unspecified fields retain demonstration defaults.
All output calculations still carry demonstration=True. Policy snapshots include
version, rate date, destination country/city and exact decimal rates/fees. Proposals
show a 24-hour UTC expiry and Russian cost labels/warnings. If a saved calculation
contains assumptions.listing_snapshot, proposal rendering uses that immutable
snapshot rather than the current listing. No shared settings/config were changed.
