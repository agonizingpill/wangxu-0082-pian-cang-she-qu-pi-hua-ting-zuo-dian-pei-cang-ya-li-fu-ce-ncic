"""HTTP surface for paired 180-degree cushion retests."""
from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain import retest

router = APIRouter(tags=["Paired orientation retest"])


# --------------------------------------------------------------------------- #
# Case creation — the 配案入口 is the existing fitting resource
# --------------------------------------------------------------------------- #

@router.post("/fittings/{code}/retest-cases", status_code=201)
@router.post("/fittings/{code}/retests", status_code=201)
def create_fitting_retest(code: str, data: retest.CaseCreateInput | None = None,
                          user=Depends(allow("operator", "admin"))):
    payload = data or retest.CaseCreateInput()
    payload.fitting = code
    with transaction() as conn:
        return retest.create_case(conn, payload, user["username"])


@router.get("/fittings/{code}/retest-cases")
@router.get("/fittings/{code}/retests")
def fitting_retests(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return {"fitting": code, "retest_cases": retest.list_for_fitting(conn, code)}


@router.post("/retest-cases", status_code=201)
@router.post("/retests", status_code=201)
def create_retest(data: retest.CaseCreateInput, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return retest.create_case(conn, data, user["username"])


@router.get("/retest-cases/{code}")
@router.get("/retests/{code}")
def retest_detail(code: str, wait: float | None = Query(default=None, ge=0, le=30),
                  _user=Depends(allow())):
    # Optional short long-poll: concurrent shifts can wait for the partner
    # orientation and read the same concluded verdict from one response.
    import time
    deadline = time.monotonic() + (wait or 0)
    with transaction() as conn:
        view = retest.get_view(conn, code)
    while wait and view["status"] == "collecting" and time.monotonic() < deadline:
        time.sleep(0.1)
        with transaction() as conn:
            view = retest.get_view(conn, code)
    return view


# --------------------------------------------------------------------------- #
# Orientation evidence submission (two shifts, two orientations)
# --------------------------------------------------------------------------- #

@router.post("/retest-cases/{code}/orientations", status_code=201)
@router.post("/retests/{code}/orientations", status_code=201)
def submit_orientation(code: str, data: retest.OrientationBundleInput,
                       user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return retest.submit_bundle(conn, code, data, user["username"])


@router.post("/retest-cases/{code}/maps", status_code=201)
@router.post("/retests/{code}/maps", status_code=201)
def submit_retest_map(code: str, data: retest.RetestMapInput,
                      user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return retest.submit_map(conn, code, data, user["username"])


@router.post("/retest-cases/{code}/conclude")
@router.post("/retests/{code}/conclude")
def conclude_retest(code: str, _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return retest.conclude(conn, code)


# --------------------------------------------------------------------------- #
# Supervisor sign-off — idempotent, keeps the original loan order
# --------------------------------------------------------------------------- #

@router.post("/retest-cases/{code}/loan", status_code=201)
@router.post("/retests/{code}/loan", status_code=201)
def sign_retest_loan(code: str, data: retest.RetestLoanInput,
                     user=Depends(allow("admin"))):
    with transaction() as conn:
        return retest.sign_loan(conn, code, data, user["username"])


# --------------------------------------------------------------------------- #
# Batch: 24 paired pads -> conclusions within 40 seconds
# --------------------------------------------------------------------------- #

@router.post("/retest-batches", status_code=201)
@router.post("/retest-batch", status_code=201)
def create_batch(data: retest.BatchCreateInput, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return retest.run_batch(conn, data, user["username"])


@router.post("/retest-batches/demo", status_code=201)
def demo_batch(user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return retest.run_demo_batch(conn, user["username"])


@router.get("/retest-batches/{code}")
@router.get("/retest-batch/{code}")
def batch_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return retest.get_batch(conn, code)
