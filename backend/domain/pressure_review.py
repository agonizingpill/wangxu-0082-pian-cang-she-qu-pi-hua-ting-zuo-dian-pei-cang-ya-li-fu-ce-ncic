"""Run both load scenarios with references from the actual hull family."""
from core.errors import DomainError
from core.jobs import enqueue
from domain import kernel_pressure, seat_inventory, static_maps


def queue(conn, row):
    if {trial["load_state"] for trial in static_maps.tests(conn,row["code"])} != {"empty","loaded"}:
        raise DomainError(409,"A fitting requires separate empty and occupied recorded maps")
    conn.execute("UPDATE seat_fittings SET phase='queued' WHERE code=%s",(row["code"],))
    return enqueue(conn,"reconstruct_seat_pressure",{"code":row["code"]})


def estimate(conn, code):
    fitting=seat_inventory.load(conn,code,lock=True,phase="queued")
    style=conn.execute("SELECT profile FROM rental_hulls WHERE code=%s",(fitting["hull"],)).fetchone()["profile"]
    for actual in static_maps.tests(conn,code):
        name=actual["load_state"]
        rows=conn.execute("SELECT ref,meter_points FROM pressure_references WHERE profile=%s AND load_state=%s ORDER BY ref LIMIT 160",
                          (style,name)).fetchall()
        projected=kernel_pressure.reconstruct(rows,actual["meter_points"])
        conn.execute(
            "INSERT INTO pressure_fits(fitting,load_state,reconstructed,kernel_axes,relative_residual,maximum_residual,"
            "training_digest) VALUES (%s,%s,%s,%s,%s,%s,%s)",(code,name,*projected),
        )
    conn.execute("UPDATE seat_fittings SET phase='assessed' WHERE code=%s",(code,))
    return {"states":scores(conn,code)}


def scores(conn, code):
    return conn.execute("SELECT * FROM pressure_fits WHERE fitting=%s ORDER BY load_state",(code,)).fetchall()
