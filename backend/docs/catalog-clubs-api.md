# Public Club Listing API

## Endpoint

`GET /api/catalog/clubs/`

Public, read-only, and unauthenticated. The endpoint only reads PostgreSQL and never writes.

Default behavior:

- City: `mashhad`
- Page: `1`
- Page size: `12`
- Maximum page size: `50`
- Sort: `relevant`
- Price filter: `all`

Only rows with `clubs.status = 'published'` and `clubs.deleted_at IS NULL` are returned.

## Query parameters

| Parameter | Type | Default | Rules |
|---|---|---|---|
| `q` | string | empty | Max 100 chars. Case-insensitive `ILIKE` over name, full address, short address, short description, and sport names. `%`, `_`, and `\` are escaped literally. No `pg_trgm` required. |
| `city` | string | `mashhad` | City slug or small integer ID. Empty means the default. |
| `neighborhood` | string | none | Neighborhood slug, name, or small integer ID. Name/slug matches within the selected city. |
| `sport` | string | none | Sport ID or sport name. |
| `type` | string | none | Club type small integer ID, slug, or name. |
| `price` | enum | `all` | `all`, `under_1m`, `1m_2m`, `over_2m`, `inquiry_only`. |
| `fac` | comma-separated/repeated string | none | Facility IDs. All requested facilities must be present. Max 50 unique IDs. |
| `sort` | enum | `relevant` | `relevant`, `newest`, `oldest`, `alpha_asc`, `alpha_desc`. |
| `page` | positive integer | `1` | Invalid values return 400. |
| `page_size` | positive integer | `12` | Must be 1–50; larger values return 400. |

Price semantics:

- `under_1m`: `has_price = true` and `price_min_toman <= 1,000,000` (inclusive).
- `1m_2m`: overlaps `[1,000,000, 2,000,000]` inclusively. The SQL uses `price_min_toman <= 2,000,000` and `COALESCE(price_max_toman, price_min_toman) >= 1,000,000`.
- `over_2m`: `COALESCE(price_max_toman, price_min_toman) > 2,000,000` (strictly greater).
- `inquiry_only`: `has_price = false`.
- A NULL maximum is treated as the minimum for boundary evaluation. This is conservative and avoids assuming an open-ended upper bound.

Facility filtering uses `NOT EXISTS` over the requested ID array, so every requested facility must exist for the club. Unknown facility IDs produce an empty result rather than a server error.

## Ordering

All orderings end with the unique `c.id` tie-breaker.

- `relevant`: featured first, then `display_order DESC`, `published_at DESC NULLS LAST`, `id`.
- `newest`: `published_at DESC NULLS LAST`, `id`.
- `oldest`: `published_at ASC NULLS LAST`, `id`.
- `alpha_asc`: `name ASC`, `id`.
- `alpha_desc`: `name DESC`, `id`.

`sort` is a strict allowlist; raw user input is never interpolated into `ORDER BY`.

## Response

```json
{
  "count": 0,
  "total_pages": 0,
  "current_page": 1,
  "page_size": 12,
  "results": []
}
```

Each result contains public club fields only:

- Identity: `id`, `legacy_key`, `slug`, `name`
- References: `type`, `city`, `neighborhood` objects
- Address/description: `short_address`, `full_address`, `location_hint`, `short_description`, `description`
- Catalog: `sports`, `facilities`, `images`, `hours`
- Price: `price` with `has_price`, `min_toman`, `max_toman`, `label`
- Public contact/marketing: `phone`, `website_url`, `instagram_handle`, `telegram_handle`
- Public ordering/analytics counters: `is_featured`, `display_order`, `views_count`, `search_impressions`, `phone_clicks`
- Timestamps: `created_at`, `updated_at`, `published_at`

Never exposed: `manager_user_id`, `submitted_by_user_id`, `rejection_reason`, `deleted_at`, passwords/session/OTP data, and private user information.

## Club detail endpoint

`GET /api/catalog/clubs/<identifier>/`

Public, read-only, and unauthenticated. The identifier may be:

- a canonical club UUID (hyphenated or compact),
- a non-empty `legacy_key`,
- a unique `slug`.

Resolution precedence: a syntactically valid UUID is treated as a UUID; every other non-empty identifier is matched with `(c.legacy_key = %s OR c.slug = %s)`. The response is the same public club object as one list result, without a wrapper.

Behavior:

- `200` with the club object when the club is `published` and not deleted.
- `404` with `{"detail": "...", "code": "not_found"}` when the identifier is valid but the club is missing, unpublished, or deleted. This avoids leaking existence for private/unpublished rows.
- `400` with `{"detail": "...", "code": "invalid_identifier", "parameter": "identifier"}` when the identifier is empty or longer than 200 characters.
- `405` for non-GET methods.
- One `SELECT` with the same public columns and lateral JSON aggregations as the list page; no count query and no writes.

Example:

```http
GET /api/catalog/clubs/club-sajjad-arena/
```

```json
{
  "id": "club-sajjad-arena",
  "legacy_key": "club-sajjad-arena",
  "slug": "sajjad-grand-arena",
  "name": "مجموعه ورزشی سجاد آرنا",
  "...": "..."
}
```

The list endpoint remains paginated/filterable. The detail endpoint is intentionally single-row and does not accept query filters.

## SQL and security rules

- Explicit columns only; no `SELECT *`.
- All user values are query parameters.
- Dynamic ordering uses a strict allowlist.
- No `pg_trgm` dependency; text search uses parameterized `ILIKE`.
- Facilities use `unnest(%s::varchar[])` with a parameter list and a `NOT EXISTS` requirement for all IDs.
- The list endpoint performs only `SELECT` statements: one count query and one page query with lateral JSON aggregations. There is no N+1 query pattern.
- The detail endpoint performs a single `SELECT` with the same explicit columns and lateral JSON aggregations, filtered by `c.id` or by `(legacy_key, slug)`, plus `published`/`deleted` predicates and `LIMIT 1`.
- Both endpoints do not write, update, insert, delete, or run migrations/seeds.

## Tests and verification status

`backend/tests/test_catalog_clubs_api.py` uses mocked cursors. It verifies defaults, pagination/offset, deterministic ordering, filter clauses/parameters, price boundaries and NULL maximum handling, invalid parameters returning 400, non-GET 405 responses, SQL parameterization/LIKE escaping, absence of private result fields, detail lookup by UUID/legacy_key/slug, 404 for missing clubs, 400 for oversized identifiers, and detail 405 responses.

`backend/tests/test_catalog_detail_stdlib.py` is runnable without Django/PostgreSQL/DRF. It verifies UUID/compact-UUID/legacy_key/slug parameter binding, the published/not-deleted predicates, single-query detail execution, public-only serialization, empty/oversized identifier rejection before database access, URL wiring, GET-only view decorators, and `q` search with five parameterized `ILIKE` patterns (four club fields plus one sport-name `EXISTS`), wildcard escaping, and no SQL interpolation.

Live PostgreSQL integration is not verified in this step. No isolated test database was confirmed, so no integration test was run against a database. `tests/db-integration.test.mjs` remains untouched and must not be run without an isolated test database.