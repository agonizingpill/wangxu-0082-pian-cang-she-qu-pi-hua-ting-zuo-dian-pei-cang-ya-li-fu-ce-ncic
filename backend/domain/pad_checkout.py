"""Manage separate physical trial evidence and a uniquely occupied loan."""
from pydantic import BaseModel
from core.errors import DomainError
from domain import pressure_review, seat_inventory as inv, static_maps


class LoanInput(BaseModel):
    ticket: inv.Code


class ReturnInput(BaseModel):
    return_ticket: inv.Code


def signature(conn,row,data,actor):
    code=row["code"]
    existing=conn.execute("SELECT * FROM pad_loans WHERE fitting=%s",(code,)).fetchone()
    if existing is not None:
        # Retry / late sign-off for the same physical fitting must keep the
        # original loan order instead of minting a duplicate.
        return existing
    evidence=static_maps.tests(conn,code)
    scores=pressure_review.scores(conn,code)
    if len(evidence)!=2 or len(scores)!=2 or any(
        not item["brackets_latched"] or abs(item["level_delta_mm"])>3 for item in evidence
    ):
        raise DomainError(409,"Both empty and loaded static levels and latched brackets must be witnessed")
    if any(s["relative_residual"]>s["maximum_residual"] for s in scores):
        raise DomainError(409,"Static pressure distribution is outside its reconstructed reference")
    grant=conn.execute(
        "INSERT INTO pad_loans(fitting,hull,pad,ticket,approved_by) VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (code,row["hull"],row["pad"],data.ticket,actor),
    ).fetchone()
    conn.execute("UPDATE seat_fittings SET phase='loaned' WHERE code=%s",(code,))
    return grant


def reclaim(conn, row, data, actor):
    item=conn.execute("UPDATE pad_loans SET return_ticket=%s,received_by=%s WHERE fitting=%s RETURNING *",
                      (data.return_ticket,actor,row["code"])).fetchone()
    conn.execute("UPDATE seat_fittings SET phase='returned' WHERE code=%s",(row["code"],))
    return item
