"""Register exact static-hull cavity, bracket geometry and rental fittings."""
from typing import Annotated
from pydantic import BaseModel, Field, StringConstraints
from core.errors import DomainError

Code = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9-]{2,35}$")]
Size = Annotated[int, Field(ge=50, le=1000, strict=True)]


class HullInput(BaseModel):
    code: Code
    profile: Code
    cavity_width_mm: Size
    bracket_pitch_mm: Size


class PadInput(BaseModel):
    code: Code
    width_mm: Size
    bracket_pitch_mm: Size


class FitInput(BaseModel):
    code: Code
    hull: Code
    pad: Code


def add_hull(conn, data):
    return conn.execute(
        "INSERT INTO rental_hulls(code,profile,cavity_width_mm,bracket_pitch_mm) "
        "VALUES (%(code)s,%(profile)s,%(cavity_width_mm)s,%(bracket_pitch_mm)s) RETURNING *", data.model_dump(),
    ).fetchone()


def add_pad(conn, data):
    return conn.execute(
        "INSERT INTO seat_pads(code,width_mm,bracket_pitch_mm) "
        "VALUES (%(code)s,%(width_mm)s,%(bracket_pitch_mm)s) RETURNING *", data.model_dump(),
    ).fetchone()


def open_fit(conn, data):
    hull = conn.execute("SELECT * FROM rental_hulls WHERE code=%s", (data.hull,)).fetchone()
    pad = conn.execute("SELECT * FROM seat_pads WHERE code=%s", (data.pad,)).fetchone()
    if hull is None or pad is None:
        raise DomainError(404, "Hull or physical pad is not registered")
    if pad["width_mm"] > hull["cavity_width_mm"] or abs(pad["bracket_pitch_mm"]-hull["bracket_pitch_mm"]) > 3:
        raise DomainError(409, "Pad exceeds the actual hull width or bracket interface")
    return conn.execute(
        "INSERT INTO seat_fittings(code,hull,pad) VALUES (%s,%s,%s) RETURNING *",
        (data.code,data.hull,data.pad),
    ).fetchone()


def load(conn, code, *, lock=False, phase=None):
    row=conn.execute("SELECT * FROM seat_fittings WHERE code=%s"+(" FOR UPDATE" if lock else " FOR SHARE"),
                     (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Static seating fitting not recorded")
    if phase is not None and row["phase"]!=phase:
        raise DomainError(409,f"Static fitting must be {phase}")
    return row
