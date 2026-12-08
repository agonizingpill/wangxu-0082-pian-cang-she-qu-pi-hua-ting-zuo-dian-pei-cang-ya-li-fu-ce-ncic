"""Worker calculation for the static pressure reconstruction."""
from core.errors import DomainError
from domain.pressure_review import estimate


def run(conn,kind,payload):
    if kind=="reconstruct_seat_pressure":
        return estimate(conn,payload["code"])
    raise DomainError(422,"Unknown seat pad fitting task")
