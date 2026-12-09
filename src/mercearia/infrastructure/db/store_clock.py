"""O relógio da loja no banco (papel merc_domain): só anda para frente."""

from datetime import datetime

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork

_ADVANCE = """
    UPDATE core.store_clock
       SET current_at = %(at)s
     WHERE id = 1 AND current_at < %(at)s
    RETURNING current_at
"""

_CURRENT = "SELECT current_at FROM core.store_clock WHERE id = 1"


class PostgresStoreClock:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def advance_to(self, instant: datetime) -> datetime:
        """Avança até o instante e devolve o agora da loja.

        Se o relógio já está à frente, ele fica onde está: o agora da loja nunca
        volta, e é ele que impede registrar fatos do futuro (R28).
        """
        if instant.utcoffset() is None:
            raise ValueError("o instante precisa de fuso horário")
        with UnitOfWork(self._conninfo, DatabaseRole.DOMAIN) as uow:
            connection = uow.connection
            row = connection.execute(_ADVANCE, {"at": instant}).fetchone()
            if row is None:
                row = connection.execute(_CURRENT).fetchone()
            if row is None:
                raise LookupError("o relógio da loja não foi iniciado")
            uow.commit()
        now: datetime = row[0]
        return now
