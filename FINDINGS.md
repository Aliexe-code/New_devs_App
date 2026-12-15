# Findings: Property Revenue Dashboard

## How I investigated
1. Read the reported symptoms and the revenue path end to end: `Dashboard.tsx` → `GET /api/v1/dashboard/summary` → `services/cache.py` → `services/reservations.py` → Postgres.
2. Read `database/seed.sql` to know the correct numbers in advance.
3. Logged in as both clients and compared what the dashboard showed with the seed data.

The seed data has some important details:
- `prop-001` exists for **both** tenants (Sunset: Beach House Alpha, Paris; Ocean: Mountain Lodge Beta, New York).
- `res-tz-1` checks in at `2024-02-29 23:30 UTC`, which is `2024-03-01 00:30` in Paris, so it counts as **March** for that property.
- Amounts are stored as `NUMERIC(10,3)` (e.g. 333.333 + 333.333 + 333.334).

## Bugs, root causes and fixes

| # | Symptom | Root cause | Fix | File |
|---|---|---|---|---|
| 1 | Ocean sees another company's revenue after a refresh (privacy) | Redis cache key was `revenue:{property_id}`. `prop-001` belongs to both tenants, so whichever tenant loaded first had its totals served to the other for 5 minutes | Key is now `revenue:{tenant_id}:{property_id}` | `backend/app/services/cache.py` |
| 2 | Sunset's numbers don't match their records | `DatabasePool` built its URL from `settings.supabase_db_*`, which don't exist, so it always failed (also used `QueuePool`, which async engines reject). `calculate_total_revenue` then **silently returned hardcoded mock totals** (e.g. prop-001 = 1000.00 instead of 2250.00) | Use `DATABASE_URL` with asyncpg and the default async pool. Also added `sqlalchemy[asyncio]` to requirements: without `greenlet`, SQLAlchemy's async engine cannot even be imported | `backend/app/core/database_pool.py`, `backend/requirements.txt` |
| 3 | Fake data shown as real when the DB is down | `except` branch returned mock numbers keyed only by property_id (not tenant) | Removed the fallback. The endpoint returns **503** instead of made-up numbers. Also fixed `get_session()` not being awaited and a new engine being created per request | `backend/app/services/reservations.py`, `api/v1/dashboard.py` |
| 4 | Sunset's March totals off (timezone) | Monthly revenue used naive `datetime(year, month, 1)`, i.e. UTC month boundaries, so the Paris check-in at 00:30 on March 1 counted as February | Month bounds are built in the **property's timezone** (`properties.timezone`) with `zoneinfo` | `backend/app/services/reservations.py` (`month_bounds_utc`, `calculate_monthly_revenue`) |
| 5 | Totals "a few cents off" | 3-decimal amounts were turned into `float` and rounded in JS with `Math.round(x*100)/100`, which suffers from binary float error | Sum exact `NUMERIC` values, then round once to cents with `Decimal.quantize(ROUND_HALF_UP)`. API also returns `total_revenue_str` | `reservations.py`, `dashboard.py` |
| 6 | Clients see each other's property names | `Dashboard.tsx` hardcoded all 5 properties for every client (Ocean's prop-001 was labelled "Beach House Alpha") | New tenant-scoped `GET /api/v1/dashboard/properties`; the dropdown loads from it | `dashboard.py`, `Dashboard.tsx`, `secureApi.ts` |
| 7 | Unknown users get Sunset's data | `TenantResolver.resolve_tenant_id` defaulted to `"tenant-a"`, and the summary endpoint fell back to `"default_tenant"` | Return no tenant and respond **403** | `backend/app/core/tenant_resolver.py`, `dashboard.py` |
| 8 | Totals always labelled USD | `reservations.currency` was ignored: every amount was summed and labelled `USD` | Group by currency. A single currency is labelled correctly; mixed currencies are returned per currency instead of being added together | `reservations.py`, `dashboard.py` |

## Expected numbers after the fix (all-time totals from seed)
| Client | Property | Total | Reservations |
|---|---|---|---|
| Sunset | prop-001 Beach House Alpha | 2,250.00 | 4 |
| Sunset | prop-002 City Apartment Downtown | 4,975.50 | 4 |
| Sunset | prop-003 Country Villa Estate | 6,100.50 | 2 |
| Ocean | prop-001 Mountain Lodge Beta | 0.00 | 0 |
| Ocean | prop-004 Lakeside Cottage | 1,776.50 | 4 |
| Ocean | prop-005 Urban Loft Modern | 3,256.00 | 3 |

## Verified against the running API
Logged in as each client through `/api/v1/auth/login` and called `/dashboard/properties` and `/dashboard/summary`. Every total matches the table above. Ocean's `prop-001` returns 0.00 even right after Sunset loaded its `prop-001`, and Redis now holds separate keys (`revenue:tenant-a:prop-001`, `revenue:tenant-b:prop-001`). Monthly check for Sunset `prop-001`: March 2024 = 2250.00, Feb 2024 = 0.00.

## Code review follow-ups
After a code review I also: resolved the tenant from the verified token's `app_metadata` (not just hardcoded emails), locked pool creation against concurrent first requests, parsed `DATABASE_URL` with `make_url`, added error/empty states to the dashboard, cleared stale revenue errors, and awaited `get_session` in `get_db_session`.

## Tests
`backend/tests/test_revenue_logic.py`: cent rounding (incl. 3.175 → 3.18), exact summing of 3-decimal amounts, the Paris vs UTC month boundary for `res-tz-1`, and the December year rollover.

```
cd backend && pip install pytest sqlalchemy && python -m pytest -q tests
```

## Running locally
`docker-compose up --build`. With Podman on Fedora I used `podman-compose --podman-build-args='--network=host' up --build`. This needs the images pulled with full names (`docker.io/library/...`) and `chcon -Rt container_file_t backend database` for SELinux. None of this changes the app.

## What I'd do with more time
- Add a month/year selector to the dashboard that uses `calculate_monthly_revenue`
- Currency conversion: mixed-currency properties are now reported per currency (`totals_by_currency`), but the UI only shows single-currency totals and there are no exchange rates
- Add API tests with two tenants requesting the same `prop-001` to guard the cache key
- Invalidate the revenue cache when reservations change
