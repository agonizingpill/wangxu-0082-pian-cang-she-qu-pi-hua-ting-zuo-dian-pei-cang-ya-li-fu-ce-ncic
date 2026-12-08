"""Witness both the empty static test and an actual loaded seat measurement."""
from enum import StrEnum
from typing import Annotated
from pydantic import BaseModel, Field
from core.errors import DomainError
from domain import seat_inventory as inv

Map = Annotated[list[Annotated[float,Field(ge=0,le=1000)]],Field(min_length=6,max_length=6)]


class LoadState(StrEnum):
    empty="empty"
    loaded="loaded"


class TrialInput(BaseModel):
    load_state: LoadState
    tray_ref: inv.Code
    load_kg: int = Field(ge=0,le=200,strict=True)
    level_delta_mm: int = Field(ge=-30,le=30,strict=True)
    brackets_latched: bool
    meter_points: Map


class ReferenceInput(BaseModel):
    ref: inv.Code
    profile: inv.Code
    load_state: LoadState
    meter_points: Map


def add(conn, row, data, actor):
    if (data.load_state==LoadState.empty and data.load_kg!=0) or (
        data.load_state==LoadState.loaded and not 40<=data.load_kg<=110
    ):
        raise DomainError(409,"Empty and loaded trials must reflect their actual fixture load")
    return conn.execute(
        "INSERT INTO pressure_trials(fitting,load_state,tray_ref,load_kg,level_delta_mm,brackets_latched,meter_points,"
        "witnessed_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (row["code"],data.load_state.value,data.tray_ref,data.load_kg,data.level_delta_mm,data.brackets_latched,
         data.meter_points,actor),
    ).fetchone()


def reference(conn, data):
    return conn.execute(
        "INSERT INTO pressure_references(ref,profile,load_state,meter_points) VALUES (%s,%s,%s,%s) RETURNING *",
        (data.ref,data.profile,data.load_state.value,data.meter_points),
    ).fetchone()


def tests(conn, code):
    return conn.execute("SELECT * FROM pressure_trials WHERE fitting=%s ORDER BY load_state",(code,)).fetchall()
