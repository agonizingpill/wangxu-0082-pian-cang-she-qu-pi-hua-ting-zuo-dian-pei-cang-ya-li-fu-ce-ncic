"""Paired 180-degree retest for one physical pad, idempotent loans.

The flow starts from the static fitting (配案入口) that already binds the
physical pad to its hull.  Two shifts each submit one orientation bundle
(``A`` = 0 deg, ``B`` = 180 deg), and every bundle carries both the empty and
loaded six-point maps.  Once the four slots are present the pair is judged
once, in the canonical A frame, and the single conclusion is read back with
both orientation readings.  Loan orders live in the existing ``pad_loans``
table and are never duplicated: retries and late side-swap maps converge on
the same case and the same original loan.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from time import perf_counter
import secrets
from typing import Any

import numpy as np
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from core.errors import DomainError
from domain import kernel_pressure, orientation as ori, seat_inventory as inv
from domain.static_maps import LoadState


def _code(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6).upper()}"


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    return value


class TrialFields(BaseModel):
    """One load-state six-point bench reading."""

    tray_ref: inv.Code
    load_kg: int = Field(ge=0, le=200, strict=True)
    level_delta_mm: int = Field(ge=-30, le=30, strict=True)
    brackets_latched: bool
    meter_points: list[float] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def _check_points(self) -> "TrialFields":
        if any(not 0 <= x <= 1000 for x in self.meter_points):
            raise ValueError("meter_points values must be six numbers in [0, 1000]")
        return self


class RetestMapInput(BaseModel):
    """Granular single-slot submission (one orientation, one load state)."""

    orientation: str | int | None = None
    rotation_deg: int | None = Field(default=None, ge=0, le=180)
    side: str | None = None
    load_state: LoadState
    tray_ref: inv.Code
    load_kg: int = Field(ge=0, le=200, strict=True)
    level_delta_mm: int = Field(ge=-30, le=30, strict=True)
    brackets_latched: bool
    meter_points: list[float] = Field(min_length=6, max_length=6)
    idempotency_key: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _check_points(self) -> "RetestMapInput":
        if any(not 0 <= x <= 1000 for x in self.meter_points):
            raise ValueError("meter_points values must be six numbers in [0, 1000]")
        return self

    def resolved_orientation(self) -> str:
        return ori.normalize_orientation(self.orientation, self.rotation_deg, self.side)

    def as_trial_fields(self) -> TrialFields:
        return TrialFields(
            tray_ref=self.tray_ref, load_kg=self.load_kg,
            level_delta_mm=self.level_delta_mm, brackets_latched=self.brackets_latched,
            meter_points=self.meter_points)


class OrientationBundleInput(BaseModel):
    """One shift's complete orientation evidence: both load states."""

    orientation: str | int | None = None
    rotation_deg: int | None = Field(default=None, ge=0, le=180)
    side: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)
    empty: TrialFields | None = None
    loaded: TrialFields | None = None
    maps: list[RetestMapInput] | None = None

    def resolved_orientation(self) -> str:
        return ori.normalize_orientation(self.orientation, self.rotation_deg, self.side)

    def state_payloads(self) -> dict[str, TrialFields]:
        if self.empty is not None and self.loaded is not None:
            return {"empty": self.empty, "loaded": self.loaded}
        if self.maps:
            out: dict[str, TrialFields] = {}
            for item in self.maps:
                state = item.load_state.value
                if state in out:
                    raise ValueError("Duplicate load_state in orientation bundle")
                out[state] = item.as_trial_fields()
            if set(out) == {"empty", "loaded"}:
                return out
        raise ValueError("Orientation bundle requires both empty and loaded maps")


class CaseCreateInput(BaseModel):
    code: inv.Code | None = None
    fitting: inv.Code | None = None
    pad: inv.Code | None = None
    wave: int = Field(default=1, ge=1, le=99)
    idempotency_key: str | None = Field(default=None, max_length=120)
    batch: str | None = Field(default=None, max_length=40)


class RetestLoanInput(BaseModel):
    ticket: inv.Code
    idempotency_key: str | None = Field(default=None, max_length=120)


class BatchItemInput(BaseModel):
    fitting: inv.Code | None = None
    pad: inv.Code | None = None
    case_code: inv.Code | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)
    orientations: dict[str, OrientationBundleInput] | list[OrientationBundleInput] = Field(
        min_length=1, max_length=2)


class BatchCreateInput(BaseModel):
    code: str | None = Field(default=None, max_length=40)
    idempotency_key: str | None = Field(default=None, max_length=120)
    items: list[BatchItemInput] = Field(min_length=1, max_length=240)


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #

def _case_row(conn, code: str, *, lock: bool = False) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM retest_cases WHERE code=%s" + (" FOR UPDATE" if lock else ""),
        (code,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Paired retest case not found")
    return row


def _map_rows(conn, code: str) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT * FROM retest_maps WHERE case_code=%s ORDER BY orientation, load_state",
        (code,),
    ).fetchall()


def _two_readings_from_maps(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    entries = {
        o: {"orientation": o,
            "orientation_label": "0° 原位" if o == ori.ORIENTATION_A else "180° 换边",
            "raw_bias_empty": None, "raw_bias_loaded": None,
            "canonical_bias_empty": None, "canonical_bias_loaded": None,
            "points_empty": None, "points_loaded": None}
        for o in ori.ORIENTATIONS
    }
    for row in rows:
        o, state = row["orientation"], row["load_state"]
        points = [float(x) for x in row["meter_points"]]
        canonical = ori.canonicalize(points, o)
        entries[o][f"raw_bias_{state}"] = ori.side_bias(points)
        entries[o][f"canonical_bias_{state}"] = ori.side_bias(canonical)
        entries[o][f"points_{state}"] = points
    return [entries[o] for o in ori.ORIENTATIONS]


def get_view(conn, code: str) -> dict[str, Any]:
    case = _case_row(conn, code)
    rows = _map_rows(conn, code)
    detail = case["detail"] or {}
    loan = conn.execute(
        "SELECT * FROM pad_loans WHERE fitting=%s OR (pad=%s AND return_ticket IS NULL) "
        "ORDER BY (return_ticket IS NULL) DESC, ticket LIMIT 1",
        (case["fitting"], case["pad"]),
    ).fetchone()
    have = {(r["orientation"], r["load_state"]) for r in rows}
    missing = [f"{o}:{s}" for o in ori.ORIENTATIONS for s in ori.LOAD_STATES
               if (o, s) not in have]
    view = {
        "code": case["code"],
        "batch": case["batch"],
        "fitting": case["fitting"],
        "hull": case["hull"],
        "pad": case["pad"],
        "wave": case["wave"],
        "status": case["status"],
        "verdict": case["verdict"],
        "final_conclusion": case["verdict"],
        "conclusion": detail if case["status"] in ("concluded", "signed") else None,
        "two_readings": detail.get("two_readings") if detail else _two_readings_from_maps(rows),
        "readings": [_jsonable({k: r[k] for k in (
            "orientation", "load_state", "tray_ref", "load_kg", "level_delta_mm",
            "brackets_latched", "meter_points", "raw_bias", "submitted_by",
            "submitted_at", "idempotency_key")}) for r in rows],
        "missing_slots": missing,
        "loan": _jsonable(dict(loan)) if loan else None,
        "created_by": case["created_by"],
        "created_at": _jsonable(case["created_at"]),
        "concluded_at": _jsonable(case["concluded_at"]),
        "signed_at": _jsonable(case["signed_at"]),
    }
    return _jsonable(view)


def list_for_fitting(conn, fitting_code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT code, batch, pad, wave, status, verdict, created_by, created_at, "
        "concluded_at, signed_at FROM retest_cases WHERE fitting=%s ORDER BY created_at DESC",
        (fitting_code,),
    ).fetchall()
    return _jsonable([dict(r) for r in rows])


def get_batch(conn, code: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM retest_batches WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Retest batch not found")
    return _jsonable(dict(row))


# --------------------------------------------------------------------------- #
# Case creation (idempotent per physical pad)
# --------------------------------------------------------------------------- #

def _resolve_fitting(conn, data: CaseCreateInput) -> dict[str, Any]:
    if data.fitting:
        row = conn.execute("SELECT * FROM seat_fittings WHERE code=%s",
                           (data.fitting,)).fetchone()
        if row is None:
            raise DomainError(404, "Static fitting (配案) not recorded")
        return row
    if data.pad:
        row = conn.execute(
            "SELECT * FROM seat_fittings WHERE pad=%s ORDER BY code LIMIT 1",
            (data.pad,),
        ).fetchone()
        if row is None:
            raise DomainError(409, "该实体垫还没有配案记录，请先从配案入口建立 fitting")
        return row
    raise DomainError(422, "Retest case requires a fitting code (or a registered pad)")


def create_case(conn, data: CaseCreateInput, actor: str) -> dict[str, Any]:
    fitting = _resolve_fitting(conn, data)
    pad_code, hull_code, fitting_code = fitting["pad"], fitting["hull"], fitting["code"]

    # Serialise concurrent case creation for the same physical pad.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                 (f"retest-case-pad:{pad_code}",))

    if data.idempotency_key:
        existing = conn.execute(
            "SELECT code FROM retest_cases WHERE idempotency_key=%s",
            (data.idempotency_key,),
        ).fetchone()
        if existing:
            view = get_view(conn, existing["code"])
            view["replayed"] = True
            return view

    open_case = conn.execute(
        "SELECT code FROM retest_cases WHERE pad=%s AND status IN ('collecting','concluded') "
        "ORDER BY created_at DESC LIMIT 1", (pad_code,),
    ).fetchone()
    if open_case is not None:
        view = get_view(conn, open_case["code"])
        view["reused_open_case"] = True
        return view

    code = data.code or _code("RT")
    if conn.execute("SELECT 1 FROM retest_cases WHERE code=%s", (code,)).fetchone():
        raise DomainError(409, f"Retest case code {code} already exists")
    if data.batch and not conn.execute("SELECT 1 FROM retest_batches WHERE code=%s",
                                       (data.batch,)).fetchone():
        raise DomainError(404, f"Retest batch {data.batch} not found")
    conn.execute(
        "INSERT INTO retest_cases(code,batch,fitting,hull,pad,wave,idempotency_key,created_by) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        (code, data.batch, fitting_code, hull_code, pad_code, data.wave,
         data.idempotency_key, actor),
    )
    return get_view(conn, code)


# --------------------------------------------------------------------------- #
# Map submission and conclusion
# --------------------------------------------------------------------------- #

def _validate_load(state: str, payload: TrialFields) -> None:
    if state == LoadState.empty.value and payload.load_kg != 0:
        raise DomainError(409, "Empty trial must record load_kg=0")
    if state == LoadState.loaded.value and not 40 <= payload.load_kg <= 110:
        raise DomainError(409, "Loaded trial must record a fixture load between 40 and 110 kg")


def _store_slot(conn, case: dict[str, Any], orientation: str, state: str,
                payload: TrialFields, actor: str, idem_key: str | None) -> None:
    _validate_load(state, payload)
    points = [float(x) for x in payload.meter_points]
    existing = conn.execute(
        "SELECT * FROM retest_maps WHERE case_code=%s AND orientation=%s AND load_state=%s "
        "FOR UPDATE", (case["code"], orientation, state),
    ).fetchone()
    if existing is not None:
        same = (list(existing["meter_points"]) == points
                and existing["tray_ref"] == payload.tray_ref
                and existing["load_kg"] == payload.load_kg
                and existing["level_delta_mm"] == payload.level_delta_mm
                and bool(existing["brackets_latched"]) == payload.brackets_latched)
        if same:
            return  # exact retry of the same reading: no duplicate evidence
        raise DomainError(
            409, f"{orientation}/{state} reading already recorded for this case; "
                 "retries must resend the identical map or open a new retest wave")
    conn.execute(
        "INSERT INTO retest_maps(case_code,orientation,load_state,tray_ref,load_kg,"
        "level_delta_mm,brackets_latched,meter_points,raw_bias,submitted_by,idempotency_key) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (case["code"], orientation, state, payload.tray_ref, payload.load_kg,
         payload.level_delta_mm, payload.brackets_latched, points,
         ori.side_bias(points), actor, idem_key),
    )


def _idem_replay(conn, key: str, request_digest: str) -> dict[str, Any] | None:
    record = conn.execute(
        "SELECT request_digest, response_body FROM retest_idempotency WHERE idempotency_key=%s",
        (key,),
    ).fetchone()
    if record is None:
        return None
    if record["request_digest"] != request_digest:
        raise DomainError(409, "Idempotency key was reused with a different request body")
    body = record["response_body"] or {}
    body["replayed"] = True
    return _jsonable(body)


def _idem_store(conn, key: str, scope: str, request_digest: str,
                body: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO retest_idempotency(idempotency_key,scope,request_digest,status_code,"
        "response_body) VALUES (%s,%s,%s,200,%s) ON CONFLICT (idempotency_key) DO NOTHING",
        (key, scope, request_digest, Jsonb(body)),
    )


def _mirror_official_evidence(conn, case: dict[str, Any], result: dict[str, Any],
                              model_scores: dict[str, dict[str, Any]]) -> None:
    """Publish the reconciled pair field onto the legacy fitting trial/fit tables.

    This keeps the original ``/fittings/{code}`` readback and loan path working
    for a retested fitting; the authoritative paired evidence stays in
    ``retest_maps``.
    """
    all_rows = _map_rows(conn, case["code"])
    for state in ori.LOAD_STATES:
        combined = result["combined_points"].get(state)
        if combined is None:
            continue
        state_rows = [r for r in all_rows if r["load_state"] == state]
        latched = all(bool(r["brackets_latched"]) for r in state_rows)
        level = max(abs(int(r["level_delta_mm"])) for r in state_rows)
        a_row = next((r for r in state_rows if r["orientation"] == "A"), state_rows[0])
        load_kg = 0 if state == "empty" else int(a_row["load_kg"])
        tray_ref = "RET" + hashlib.sha1(case["code"].encode()).hexdigest()[:10].upper() + \
                   ("E" if state == "empty" else "L")
        conn.execute(
            "INSERT INTO pressure_trials(fitting,load_state,tray_ref,load_kg,level_delta_mm,"
            "brackets_latched,meter_points,witnessed_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (fitting,load_state) DO UPDATE SET tray_ref=EXCLUDED.tray_ref,"
            "load_kg=EXCLUDED.load_kg,level_delta_mm=EXCLUDED.level_delta_mm,"
            "brackets_latched=EXCLUDED.brackets_latched,meter_points=EXCLUDED.meter_points,"
            "witnessed_by=EXCLUDED.witnessed_by",
            (case["fitting"], state, tray_ref, load_kg, level, latched,
             combined, case["created_by"]),
        )
        score = model_scores.get(state)
        if score is not None:
            conn.execute(
                "INSERT INTO pressure_fits(fitting,load_state,reconstructed,kernel_axes,"
                "relative_residual,maximum_residual,training_digest) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (fitting,load_state) DO UPDATE SET "
                "reconstructed=EXCLUDED.reconstructed,kernel_axes=EXCLUDED.kernel_axes,"
                "relative_residual=EXCLUDED.relative_residual,"
                "maximum_residual=EXCLUDED.maximum_residual,"
                "training_digest=EXCLUDED.training_digest",
                (case["fitting"], state, score["samples"], score["axes"],
                 score["residual"], score["threshold"], score["digest"]),
            )
    conn.execute("UPDATE seat_fittings SET phase='assessed' WHERE code=%s "
                 "AND phase IN ('setup','queued')", (case["fitting"],))


def conclude_if_complete(conn, case: dict[str, Any]) -> dict[str, Any] | None:
    # A signed case (original loan already issued/kept) is immutable: a late
    # swap diagram or a retry must never downgrade it back to concluded or
    # rewrite the verdict the supervisor signed off.
    current = conn.execute("SELECT status FROM retest_cases WHERE code=%s",
                           (case["code"],)).fetchone()
    if current is not None and current["status"] == "signed":
        return None

    rows = _map_rows(conn, case["code"])
    slots: dict[tuple[str, str], dict[str, Any]] = {
        (r["orientation"], r["load_state"]): dict(r) for r in rows
    }
    if not all((o, s) in slots for o in ori.ORIENTATIONS for s in ori.LOAD_STATES):
        return None

    hull = conn.execute("SELECT profile FROM rental_hulls WHERE code=%s",
                        (case["hull"],)).fetchone()
    profile = hull["profile"] if hull else "SEAT-DECK"
    ref_rows = conn.execute(
        "SELECT load_state,meter_points FROM pressure_references WHERE profile=%s "
        "ORDER BY load_state, ref LIMIT 320", (profile,),
    ).fetchall()
    ref_bias: dict[str, list[float]] = {s: [] for s in ori.LOAD_STATES}
    refs_by_state: dict[str, list[dict[str, Any]]] = {s: [] for s in ori.LOAD_STATES}
    for r in ref_rows:
        refs_by_state[r["load_state"]].append(r)
        ref_bias[r["load_state"]].append(
            ori.side_bias([float(x) for x in r["meter_points"]]))

    model_scores: dict[str, dict[str, Any]] = {}
    for state in ori.LOAD_STATES:
        qa = ori.canonicalize(slots[("A", state)]["meter_points"], "A")
        qb = ori.canonicalize(slots[("B", state)]["meter_points"], "B")
        combined = [(x + y) / 2.0 for x, y in zip(qa, qb, strict=True)]
        if len(refs_by_state[state]) >= 12:
            samples, axes, residual, threshold, digest = kernel_pressure.reconstruct(
                refs_by_state[state], combined)
            model_scores[state] = {"residual": residual, "threshold": threshold,
                                   "digest": digest, "samples": samples, "axes": axes}

    result = ori.evaluate_pair(slots, ref_bias, model_scores)
    verdict = result["verdict"]
    if verdict not in ("pass", "fail"):
        return result
    conn.execute(
        "UPDATE retest_cases SET status='concluded', verdict=%s, detail=%s, "
        "concluded_at=now() WHERE code=%s",
        (verdict, Jsonb(_jsonable(result)), case["code"]),
    )
    case["status"] = "concluded"
    case["verdict"] = verdict
    _mirror_official_evidence(conn, case, result, model_scores)
    return result


def submit_bundle(conn, code: str, bundle: OrientationBundleInput, actor: str) -> dict[str, Any]:
    case = _case_row(conn, code, lock=True)
    key = bundle.idempotency_key
    idem_key = f"orientation-bundle:{code}:{key}" if key else None
    request_digest = ori.digest(bundle.model_dump(mode="json")) if key else None
    if idem_key and request_digest is not None:
        replay = _idem_replay(conn, idem_key, request_digest)
        if replay is not None:
            return replay

    orientation = bundle.resolved_orientation()
    for state, payload in bundle.state_payloads().items():
        _store_slot(conn, case, orientation, state, payload, actor, key)

    refreshed = _case_row(conn, code)
    conclude_if_complete(conn, refreshed)
    view = get_view(conn, code)
    view["submitted_orientation"] = orientation
    if idem_key:
        _idem_store(conn, idem_key, "retest-orientation-bundle", request_digest or "", view)
    return view


def submit_map(conn, code: str, data: RetestMapInput, actor: str) -> dict[str, Any]:
    case = _case_row(conn, code, lock=True)
    key = data.idempotency_key
    idem_key = f"orientation-map:{code}:{key}" if key else None
    request_digest = ori.digest(data.model_dump(mode="json")) if key else None
    if idem_key:
        replay = _idem_replay(conn, idem_key, request_digest)
        if replay is not None:
            return replay

    orientation = data.resolved_orientation()
    _store_slot(conn, case, orientation, data.load_state.value, data.as_trial_fields(),
                actor, key)
    refreshed = _case_row(conn, code)
    conclude_if_complete(conn, refreshed)
    view = get_view(conn, code)
    view["submitted_orientation"] = orientation
    if idem_key:
        _idem_store(conn, idem_key, "retest-orientation-map", request_digest, view)
    return view


def conclude(conn, code: str) -> dict[str, Any]:
    case = _case_row(conn, code, lock=True)
    result = conclude_if_complete(conn, case)
    if result is None:
        view = get_view(conn, code)
        raise DomainError(409, "Pair incomplete: need A/B orientations and empty/loaded maps "
                               f"(missing: {', '.join(view['missing_slots']) or 'none'})")
    return get_view(conn, code)


# --------------------------------------------------------------------------- #
# Loan signing — one order per physical pad, original order always preserved
# --------------------------------------------------------------------------- #

def sign_loan(conn, code: str, data: RetestLoanInput, actor: str) -> dict[str, Any]:
    case = _case_row(conn, code, lock=True)
    # Serialise against the legacy /fittings/{code}/loan path and against
    # concurrent signers touching the same custody sides.
    conn.execute("SELECT code FROM seat_fittings WHERE code=%s FOR UPDATE",
                 (case["fitting"],))
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                 (f"retest-loan-pad:{case['pad']}",))
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                 (f"retest-loan-hull:{case['hull']}",))

    loan_digest = ori.digest(data.model_dump(mode="json"))
    idem_key = f"retest-loan:{code}:{data.idempotency_key}" if data.idempotency_key else None
    if idem_key:
        replay = _idem_replay(conn, idem_key, loan_digest)
        if replay is not None:
            return replay

    # Keep the original order in every custody dimension the schema guards:
    # same fitting (PK), same physical pad (active partial unique), or same
    # hull/boat (active partial unique).  Retries and late sign-offs never
    # mint a second loan.
    existing = conn.execute("SELECT * FROM pad_loans WHERE fitting=%s",
                           (case["fitting"],)).fetchone()
    source = "original-fitting"
    if existing is None:
        existing = conn.execute(
            "SELECT * FROM pad_loans WHERE pad=%s AND return_ticket IS NULL ORDER BY ticket LIMIT 1",
            (case["pad"],),
        ).fetchone()
        source = "active-pad"
    if existing is None:
        existing = conn.execute(
            "SELECT * FROM pad_loans WHERE hull=%s AND return_ticket IS NULL ORDER BY ticket LIMIT 1",
            (case["hull"],),
        ).fetchone()
        source = "active-hull"
    if existing is not None:
        # The original order is kept no matter which endpoint signed it;
        # make the retest case reflect that the loan is already issued.
        conn.execute(
            "UPDATE retest_cases SET status='signed', signed_at=COALESCE(signed_at, now()) "
            "WHERE code=%s AND status <> 'signed'", (code,))
        view = get_view(conn, code)
        body = {**_jsonable(dict(existing)), "reused": True, "loan_source": source,
                "retest_case": view}
        if idem_key:
            _idem_store(conn, idem_key, "retest-loan", loan_digest, body)
        return body

    if case["status"] != "concluded" or case["verdict"] != "pass":
        raise DomainError(409, "Paired retest conclusion must be pass before signing the loan")

    grant = conn.execute(
        "INSERT INTO pad_loans(fitting,hull,pad,ticket,approved_by) VALUES (%s,%s,%s,%s,%s) "
        "RETURNING *",
        (case["fitting"], case["hull"], case["pad"], data.ticket, actor),
    ).fetchone()
    conn.execute("UPDATE seat_fittings SET phase='loaned' WHERE code=%s", (case["fitting"],))
    conn.execute("UPDATE retest_cases SET status='signed', signed_at=now() WHERE code=%s",
                 (code,))
    view = get_view(conn, code)
    body = {**_jsonable(dict(grant)), "reused": False, "loan_source": "retest",
            "retest_case": view}
    if idem_key:
        _idem_store(conn, idem_key, "retest-loan", loan_digest, body)
    return body


# --------------------------------------------------------------------------- #
# Batch of paired retests (24 pads -> conclusions well inside 40 seconds)
# --------------------------------------------------------------------------- #

def _process_batch_item(conn, item: BatchItemInput, actor: str,
                        batch_code: str | None) -> dict[str, Any]:
    if item.case_code:
        _case_row(conn, item.case_code, lock=True)
        code = item.case_code
    else:
        created = create_case(conn, CaseCreateInput(
            fitting=item.fitting, pad=item.pad,
            idempotency_key=item.idempotency_key, batch=batch_code), actor)
        code = created["code"]

    raw_pairs = (list(item.orientations.items()) if isinstance(item.orientations, dict)
                 else [(None, bundle) for bundle in item.orientations])
    submitted: list[str] = []
    for raw_orientation, bundle in raw_pairs:
        orientation = ori.normalize_orientation(
            raw_orientation if raw_orientation is not None else bundle.orientation,
            bundle.rotation_deg, bundle.side)
        bundle.orientation = orientation
        if bundle.idempotency_key is None and item.idempotency_key:
            bundle.idempotency_key = f"{item.idempotency_key}:{orientation}"
        submit_bundle(conn, code, bundle, actor)
        submitted.append(orientation)
    final = get_view(conn, code)
    conclusion = final["conclusion"] or {}
    return {
        "case_code": code,
        "fitting": final["fitting"],
        "pad": final["pad"],
        "status": final["status"],
        "verdict": final["verdict"],
        "two_readings": final["two_readings"],
        "checks": conclusion.get("checks"),
        "loan": final["loan"],
        "submitted_orientations": submitted,
    }


def run_batch(conn, data: BatchCreateInput, actor: str) -> dict[str, Any]:
    started = perf_counter()
    if data.idempotency_key:
        prior = conn.execute("SELECT result FROM retest_batches WHERE idempotency_key=%s",
                             (data.idempotency_key,)).fetchone()
        if prior is not None:
            body = _jsonable(dict(prior["result"] or {}))
            body["replayed"] = True
            return body
    code = data.code or _code("RTB")
    prior_code = conn.execute("SELECT result FROM retest_batches WHERE code=%s", (code,)).fetchone()
    if prior_code is not None:
        body = _jsonable(dict(prior_code["result"] or {}))
        body["replayed"] = True
        return body

    conn.execute(
        "INSERT INTO retest_batches(code,created_by,status,idempotency_key) "
        "VALUES (%s,%s,'running',%s)",
        (code, actor, data.idempotency_key),
    )
    results: list[dict[str, Any]] = []
    for index, item in enumerate(data.items, start=1):
        try:
            with conn.transaction():
                result = _process_batch_item(conn, item, actor, code)
            result["index"] = index
            results.append(result)
        except Exception as exc:  # one bad pad must not sink the whole batch
            results.append({"index": index, "verdict": "error", "error": str(exc),
                            "fitting": item.fitting, "pad": item.pad})

    elapsed_ms = int((perf_counter() - started) * 1000)
    verdicts = [r.get("verdict") for r in results]
    summary = {
        "batch_code": code,
        "total": len(results),
        "pass_count": verdicts.count("pass"),
        "fail_count": verdicts.count("fail"),
        "error_count": verdicts.count("error"),
        "concluded_count": sum(v in ("pass", "fail") for v in verdicts),
        "elapsed_ms": elapsed_ms,
        "limit_ms": 40000,
        "within_limit": elapsed_ms < 40000,
        "results": results,
    }
    conn.execute(
        "UPDATE retest_batches SET status='completed', item_count=%s, elapsed_ms=%s, "
        "result=%s, completed_at=now() WHERE code=%s",
        (len(results), elapsed_ms, Jsonb(_jsonable(summary)), code),
    )
    return summary


def _demo_map(i: int, state: str, token: str, orientation: str, state_code: str,
              bias_inject: float) -> TrialFields:
    """Deterministic synthetic bench map for fleet pad ``i``."""
    base = ([6, 5, 6, 5, 5, 6] if state == "empty"
            else [120, 114, 138, 132, 111, 107])
    a = (i % 7 - 3) * 0.52
    b = (i * 5 % 11 - 5) * 0.37
    noise = ([a, b, a + b, -a + b, a - b, -a] if state == "empty"
             else [a * 3, b * 4, (a + b) * 3, (-a + b) * 3, (a - b) * 3, -a * 4])
    points = [round(x + y, 3) for x, y in zip(base, noise, strict=True)]
    if bias_inject:
        for idx in ori.LEFT_INDICES:
            points[idx] = round(points[idx] + bias_inject, 3)
    return TrialFields(
        tray_ref=f"T{token}{i:02d}{orientation}{state_code}",
        load_kg=0 if state == "empty" else 69,
        level_delta_mm=(i % 5) - 2,
        brackets_latched=True,
        meter_points=points,
    )


def _fields_from_points(tray_ref: str, points: list[float], load_kg: int,
                        level: int, latched: bool) -> TrialFields:
    return TrialFields(tray_ref=tray_ref, load_kg=load_kg, level_delta_mm=level,
                       brackets_latched=latched,
                       meter_points=[round(x, 3) for x in points])


def demo_batch_input(run_token: str | None = None) -> BatchCreateInput:
    """Build the deterministic 24-pad paired fleet scenario.

    With no token the batch code and tray labels are fixed, so repeated runs
    replay the same batch instead of opening competing evidence slots.
    """
    run_token = run_token or "FLEET24"
    fixed = run_token == "FLEET24"
    items: list[BatchItemInput] = []
    for i in range(24):
        a_empty = _demo_map(i, "empty", run_token, "A", "E", 0.0)
        # Pad 1 is the story pad: a strong one-sided bias that the old
        # single-orientation judgement could flip between passes.
        a_loaded = _demo_map(i, "loaded", run_token, "A", "L", 26.0 if i == 0 else 0.0)
        b_empty = OrientationBundleInput(
            orientation="B",
            empty=_fields_from_points(
                f"T{run_token}{i:02d}BE", ori.rotate_180(a_empty.meter_points),
                a_empty.load_kg, a_empty.level_delta_mm, a_empty.brackets_latched),
            loaded=_fields_from_points(
                f"T{run_token}{i:02d}BL", ori.rotate_180(a_loaded.meter_points),
                a_loaded.load_kg, a_loaded.level_delta_mm, a_loaded.brackets_latched),
        )
        a_bundle = OrientationBundleInput(orientation="A", empty=a_empty, loaded=a_loaded)
        items.append(BatchItemInput(
            fitting=f"FIT-RT-{i + 1:02d}",
            idempotency_key=(f"demo-{run_token}-{i:02d}" if not fixed
                             else f"demo-fleet24-{i:02d}"),
            orientations={"A": a_bundle, "B": b_empty},
        ))
    code = "RTB-DEMO-FLEET24" if fixed else f"RTB-DEMO-{run_token}"
    return BatchCreateInput(code=code, idempotency_key="demo-fleet24-batch" if fixed else None,
                            items=items)


def run_demo_batch(conn, actor: str = "admin") -> dict[str, Any]:
    from domain.seed import seed_retest_fleet
    seed_retest_fleet(conn)
    return run_batch(conn, demo_batch_input(), actor)
