import asyncio
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any
from zoneinfo import ZoneInfo

from sqlalchemy import text

CENTS = Decimal("0.01")

_db_pool = None
_db_pool_lock = asyncio.Lock()


async def _get_db_pool():
    """Return one shared pool instead of building a new engine on every request."""
    global _db_pool
    if _db_pool is not None:
        return _db_pool
    # Lock so concurrent first requests don't each create (and leak) an engine.
    async with _db_pool_lock:
        if _db_pool is None:
            from app.core.database_pool import DatabasePool

            pool = DatabasePool()
            await pool.initialize()
            if not pool.session_factory:
                raise RuntimeError("Database pool not available")
            _db_pool = pool
    return _db_pool


def to_money(value) -> Decimal:
    """Round to cents with ROUND_HALF_UP. Amounts are stored with 3 decimals."""
    return Decimal(str(value or 0)).quantize(CENTS, rounding=ROUND_HALF_UP)


def month_bounds_utc(year: int, month: int, tz_name: str) -> tuple[datetime, datetime]:
    """
    Month boundaries in the property's local time, as aware datetimes.
    A Paris booking at 2024-02-29 23:30 UTC is 2024-03-01 00:30 local, so it is March revenue.
    """
    tz = ZoneInfo(tz_name or "UTC")
    start = datetime(year, month, 1, tzinfo=tz)
    end = datetime(year + 1, 1, 1, tzinfo=tz) if month == 12 else datetime(year, month + 1, 1, tzinfo=tz)
    return start, end


async def calculate_monthly_revenue(property_id: str, tenant_id: str, month: int, year: int) -> Decimal:
    """
    Calculates revenue for a specific month in the property's own timezone.
    """
    pool = await _get_db_pool()
    async with await pool.get_session() as session:
        tz_row = (await session.execute(
            text("SELECT timezone FROM properties WHERE id = :property_id AND tenant_id = :tenant_id"),
            {"property_id": property_id, "tenant_id": tenant_id},
        )).fetchone()
        if not tz_row:
            return to_money(0)

        start_date, end_date = month_bounds_utc(year, month, tz_row.timezone)
        total = (await session.execute(
            text("""
                SELECT SUM(total_amount) AS total
                FROM reservations
                WHERE property_id = :property_id
                AND tenant_id = :tenant_id
                AND check_in_date >= :start_date
                AND check_in_date < :end_date
            """),
            {"property_id": property_id, "tenant_id": tenant_id,
             "start_date": start_date, "end_date": end_date},
        )).scalar()
        return to_money(total)


async def calculate_total_revenue(property_id: str, tenant_id: str) -> Dict[str, Any]:
    """
    Aggregates revenue from database.

    Errors propagate: the old fallback returned hardcoded mock totals keyed only by
    property_id, which showed made-up (and tenant-agnostic) numbers as real revenue.
    """
    pool = await _get_db_pool()
    async with await pool.get_session() as session:
        # Group by currency so amounts in different currencies are never added together.
        rows = (await session.execute(text("""
            SELECT
                COALESCE(currency, 'USD') AS currency,
                SUM(total_amount) AS total_revenue,
                COUNT(*) AS reservation_count
            FROM reservations
            WHERE property_id = :property_id AND tenant_id = :tenant_id
            GROUP BY COALESCE(currency, 'USD')
            ORDER BY 1
        """), {"property_id": property_id, "tenant_id": tenant_id})).fetchall()

    by_currency = {r.currency: str(to_money(r.total_revenue)) for r in rows}
    count = sum(r.reservation_count for r in rows)

    if len(rows) > 1:
        # No exchange rates in the system: report each currency separately instead of a wrong sum.
        return {
            "property_id": property_id,
            "tenant_id": tenant_id,
            "total": None,
            "currency": "MIXED",
            "totals_by_currency": by_currency,
            "count": count,
        }

    currency = rows[0].currency if rows else "USD"
    # Sum the exact NUMERIC(10,3) values first, round to cents once at the end.
    return {
        "property_id": property_id,
        "tenant_id": tenant_id,
        "total": by_currency.get(currency, "0.00"),
        "currency": currency,
        "count": count,
    }


async def list_properties(tenant_id: str) -> list[Dict[str, Any]]:
    """Properties owned by this tenant only."""
    pool = await _get_db_pool()
    async with await pool.get_session() as session:
        rows = (await session.execute(
            text("SELECT id, name, timezone FROM properties WHERE tenant_id = :tenant_id ORDER BY id"),
            {"tenant_id": tenant_id},
        )).fetchall()
    return [{"id": r.id, "name": r.name, "timezone": r.timezone} for r in rows]
