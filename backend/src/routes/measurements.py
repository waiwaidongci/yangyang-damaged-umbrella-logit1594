from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from src.enums import Role
from src.security import current_user, require_any
from src.schemas.measurements import ClaimInput, RecheckInput, SupplementInput
from src.services import claims, measurements


writer = require_any(Role.ANALYST, Role.REVIEWER)

sheets_router = APIRouter(prefix="/runs/{run_id}", tags=["Measurement sheets"])
workbench_router = APIRouter(prefix="/runs/{run_id}", tags=["Workbench and claims"])


@sheets_router.post("/supplements", status_code=201)
def submit_supplement(
    run_id: UUID,
    data: SupplementInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(writer),
):
    return measurements.supplement(run_id, user["id"], data, key)


@sheets_router.get("/sheets")
def list_sheets(run_id: UUID, _user=Depends(current_user)):
    return measurements.list_sheets(run_id)


@sheets_router.post("/rechecks", status_code=201)
def submit_recheck(run_id: UUID, data: RecheckInput, user=Depends(writer)):
    return measurements.recheck(run_id, user["id"], data)


@sheets_router.get("/rechecks")
def list_rechecks(run_id: UUID, _user=Depends(current_user)):
    return measurements.list_rechecks(run_id)


@sheets_router.get("/umbrellas")
def list_umbrellas(run_id: UUID, _user=Depends(current_user)):
    return measurements.umbrellas(run_id)


@sheets_router.get("/umbrellas/{umbrella_id}")
def umbrella_detail(run_id: UUID, umbrella_id: str, _user=Depends(current_user)):
    return measurements.umbrellas(run_id, umbrella_id)


@workbench_router.post("/claims", status_code=201)
def submit_claim(
    run_id: UUID,
    data: ClaimInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(writer),
):
    return claims.claim(run_id, user["id"], data, key)


@workbench_router.get("/claims")
def list_claims(run_id: UUID, _user=Depends(current_user)):
    return claims.claim_orders(run_id)


@workbench_router.get("/claims/{order_id}")
def claim_detail(run_id: UUID, order_id: UUID, _user=Depends(current_user)):
    return claims.claim_detail(run_id, order_id)
