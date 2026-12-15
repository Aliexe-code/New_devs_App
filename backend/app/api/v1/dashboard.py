from fastapi import APIRouter, Depends, HTTPException
from typing import Dict, Any, List
from app.services.cache import get_revenue_summary
from app.core.auth import authenticate_request as get_current_user

router = APIRouter()


@router.get("/dashboard/properties")
async def get_dashboard_properties(
    current_user: dict = Depends(get_current_user)
) -> List[Dict[str, Any]]:
    """Only the logged-in tenant's properties (the frontend used a hardcoded list of all tenants' properties)."""
    from app.services.reservations import list_properties

    tenant_id = getattr(current_user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant associated with this user")
    try:
        return await list_properties(tenant_id)
    except Exception as e:
        raise HTTPException(status_code=503, detail="Properties temporarily unavailable") from e

@router.get("/dashboard/summary")
async def get_dashboard_summary(
    property_id: str,
    current_user: dict = Depends(get_current_user)
) -> Dict[str, Any]:
    
    tenant_id = getattr(current_user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant associated with this user")
    
    try:
        revenue_data = await get_revenue_summary(property_id, tenant_id)
    except Exception as e:
        # Fail loudly instead of showing placeholder numbers as real revenue.
        raise HTTPException(status_code=503, detail="Revenue data temporarily unavailable") from e
    
    # 'total' is already rounded to cents as a Decimal string; convert only for JSON.
    total = revenue_data['total']
    total_revenue = float(total) if total is not None else None
    
    return {
        "property_id": revenue_data['property_id'],
        "total_revenue": total_revenue,
        "total_revenue_str": revenue_data['total'],
        "currency": revenue_data['currency'],
        "totals_by_currency": revenue_data.get('totals_by_currency'),
        "reservations_count": revenue_data['count']
    }
