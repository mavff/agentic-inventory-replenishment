"""Adaptador PostgreSQL da porta do estoque (mercearia.inventory.ports).

Cada método roda dentro da transação da unidade de trabalho que forneceu a
conexão; quem confirma é o serviço. O SQL é explícito e parametrizado. As
regras de integridade ficam no banco (triggers e restrições); aqui ficam a
tradução dos comandos e a idempotência: um reenvio igual devolve o que já
existe, e um reenvio diferente vira IdempotencyConflict.
"""

from typing import Any

import psycopg
from psycopg.rows import TupleRow

from mercearia.inventory.domain import (
    CorrectMovement,
    OpenStock,
    RecordAdjustment,
    RecordCount,
    RecordSale,
)
from mercearia.inventory.ports import (
    AdjustmentRecorded,
    CountDivergence,
    CountRecorded,
    IdempotencyConflict,
    MovementRecorded,
    SaleRecorded,
    StockBalance,
)
from mercearia.shared.types import (
    AdjustmentId,
    CountId,
    LocationId,
    MovementId,
    ProductId,
    SaleId,
)

_IDEMPOTENCY_CONSTRAINT = "stock_movements_idempotency_key_key"

_INSERT_OPENING = """
    INSERT INTO core.stock_movements (
        location_id, product_id, kind, qty_delta, unit_cost,
        occurred_at, recorded_at, idempotency_key
    )
    VALUES (%s, %s, 'OPENING', %s, %s, %s, %s, %s)
    ON CONFLICT (idempotency_key) DO NOTHING
    RETURNING id
"""

_SELECT_OPENING = """
    SELECT id, kind, location_id, product_id, qty_delta, unit_cost,
           occurred_at, recorded_at
      FROM core.stock_movements
     WHERE idempotency_key = %s
"""

_INSERT_SALE = """
    INSERT INTO core.sales (
        location_id, external_ref, channel, occurred_at, recorded_at
    )
    VALUES (%s, %s, %s, %s, %s)
    ON CONFLICT (external_ref) DO NOTHING
    RETURNING id
"""

_INSERT_SALE_LINE = """
    INSERT INTO core.sale_lines (sale_id, line_no, product_id, qty, unit_price)
    VALUES (%s, %s, %s, %s, %s)
    RETURNING id
"""

_INSERT_SALE_MOVEMENT = """
    INSERT INTO core.stock_movements (
        location_id, product_id, kind, qty_delta,
        occurred_at, recorded_at, idempotency_key, sale_line_id
    )
    VALUES (%s, %s, 'SALE', %s, %s, %s, %s, %s)
    RETURNING id
"""

_SELECT_SALE = """
    SELECT id, location_id, channel, occurred_at, recorded_at
      FROM core.sales
     WHERE external_ref = %s
"""

_SELECT_SALE_LINES = """
    SELECT sl.line_no, sl.product_id, sl.qty, sl.unit_price, m.id
      FROM core.sale_lines AS sl
      JOIN core.stock_movements AS m ON m.sale_line_id = sl.id
     WHERE sl.sale_id = %s
     ORDER BY sl.line_no
"""

_INSERT_COUNT = """
    INSERT INTO core.physical_counts (
        location_id, product_id, counted_qty, counted_by,
        external_ref, occurred_at, recorded_at
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (external_ref) DO NOTHING
    RETURNING id
"""

_SELECT_COUNT = """
    SELECT id, location_id, product_id, counted_qty, counted_by,
           occurred_at, recorded_at
      FROM core.physical_counts
     WHERE external_ref = %s
"""

_INSERT_ADJUSTMENT = """
    INSERT INTO core.stock_adjustments (
        reason, physical_count_id, note, authorized_by
    )
    VALUES (%s, %s, %s, %s)
    RETURNING id
"""

_INSERT_ADJUSTMENT_MOVEMENT = """
    INSERT INTO core.stock_movements (
        location_id, product_id, kind, qty_delta,
        occurred_at, recorded_at, idempotency_key, adjustment_id
    )
    VALUES (%s, %s, 'ADJUSTMENT', %s, %s, %s, %s, %s)
    RETURNING id
"""

_SELECT_ADJUSTMENT = """
    SELECT a.id, m.id, m.location_id, m.product_id, m.qty_delta, a.reason,
           a.physical_count_id, a.note, a.authorized_by,
           m.occurred_at, m.recorded_at
      FROM core.stock_movements AS m
      JOIN core.stock_adjustments AS a ON a.id = m.adjustment_id
     WHERE m.idempotency_key = %s
"""

_SELECT_ORIGINAL = """
    SELECT location_id, product_id FROM core.stock_movements WHERE id = %s
"""

_INSERT_CORRECTION = """
    INSERT INTO core.stock_movements (
        location_id, product_id, kind, qty_delta,
        occurred_at, recorded_at, idempotency_key, corrects_movement_id
    )
    VALUES (%s, %s, 'CORRECTION', %s, %s, %s, %s, %s)
    ON CONFLICT (idempotency_key) DO NOTHING
    RETURNING id
"""

_SELECT_CORRECTION = """
    SELECT id, kind, corrects_movement_id, qty_delta, occurred_at, recorded_at
      FROM core.stock_movements
     WHERE idempotency_key = %s
"""

_SELECT_BALANCE = """
    SELECT on_hand_qty, avg_unit_cost
      FROM core.stock_balances
     WHERE location_id = %s AND product_id = %s
"""

_SELECT_DIVERGENCE = """
    SELECT c.counted_qty,
           COALESCE(SUM(m.qty_delta)
                    FILTER (WHERE m.recorded_at <= c.occurred_at), 0),
           COALESCE(SUM(m.qty_delta)
                    FILTER (WHERE m.occurred_at <= c.occurred_at), 0)
      FROM core.physical_counts AS c
      LEFT JOIN core.stock_movements AS m
             ON m.product_id = c.product_id AND m.location_id = c.location_id
     WHERE c.id = %s
     GROUP BY c.id, c.counted_qty
"""


def _require_same(key: str, stored: tuple[Any, ...], sent: tuple[Any, ...]) -> None:
    """Reenvio só é aceito se trouxer exatamente o que já foi gravado."""
    if stored != sent:
        raise IdempotencyConflict(
            f"a chave {key!r} foi reenviada com conteúdo diferente do já gravado"
        )


class PostgresInventoryRepository:
    """Implementa InventoryRepository com SQL explícito sobre o schema core."""

    def __init__(self, connection: psycopg.Connection[TupleRow]) -> None:
        self._connection = connection

    def open_stock(self, command: OpenStock) -> MovementRecorded:
        times = command.times
        sent = (
            "OPENING",
            command.location_id,
            command.product_id,
            command.qty,
            command.unit_cost,
            times.occurred_at,
            times.recorded_at,
        )
        row = self._optional(
            _INSERT_OPENING,
            (
                command.location_id,
                command.product_id,
                command.qty,
                command.unit_cost,
                times.occurred_at,
                times.recorded_at,
                command.idempotency_key,
            ),
        )
        if row is not None:
            return MovementRecorded(MovementId(row[0]), replayed=False)
        stored = self._one(_SELECT_OPENING, (command.idempotency_key,))
        _require_same(command.idempotency_key, stored[1:], sent)
        return MovementRecorded(MovementId(stored[0]), replayed=True)

    def record_sale(self, command: RecordSale) -> SaleRecorded:
        times = command.times
        row = self._optional(
            _INSERT_SALE,
            (
                command.location_id,
                command.external_ref,
                command.channel.value,
                times.occurred_at,
                times.recorded_at,
            ),
        )
        if row is None:
            return self._replay_sale(command)
        sale_id = SaleId(row[0])
        movement_ids: list[MovementId] = []
        for line_no, line in command.numbered_lines():
            line_row = self._one(
                _INSERT_SALE_LINE,
                (sale_id, line_no, line.product_id, line.qty, line.unit_price),
            )
            movement_row = self._one(
                _INSERT_SALE_MOVEMENT,
                (
                    command.location_id,
                    line.product_id,
                    -line.qty,
                    times.occurred_at,
                    times.recorded_at,
                    command.movement_key(line_no),
                    line_row[0],
                ),
            )
            movement_ids.append(MovementId(movement_row[0]))
        return SaleRecorded(sale_id, tuple(movement_ids), replayed=False)

    def record_count(self, command: RecordCount) -> CountRecorded:
        times = command.times
        sent = (
            command.location_id,
            command.product_id,
            command.counted_qty,
            command.counted_by,
            times.occurred_at,
            times.recorded_at,
        )
        row = self._optional(
            _INSERT_COUNT,
            (
                command.location_id,
                command.product_id,
                command.counted_qty,
                command.counted_by,
                command.external_ref,
                times.occurred_at,
                times.recorded_at,
            ),
        )
        if row is not None:
            return CountRecorded(CountId(row[0]), replayed=False)
        stored = self._one(_SELECT_COUNT, (command.external_ref,))
        _require_same(command.external_ref, stored[1:], sent)
        return CountRecorded(CountId(stored[0]), replayed=True)

    def record_adjustment(self, command: RecordAdjustment) -> AdjustmentRecorded:
        key = command.idempotency_key
        stored = self._optional(_SELECT_ADJUSTMENT, (key,))
        if stored is None:
            try:
                # Savepoint: se outra transação gravou a mesma chave no meio do
                # caminho, o ajuste órfão desta é desfeito e tratamos o reenvio.
                with self._connection.transaction():
                    return self._insert_adjustment(command)
            except psycopg.errors.UniqueViolation as error:
                if error.diag.constraint_name != _IDEMPOTENCY_CONSTRAINT:
                    raise
            stored = self._optional(_SELECT_ADJUSTMENT, (key,))
            if stored is None:
                raise IdempotencyConflict(f"a chave {key!r} já é de outro lançamento")
        times = command.times
        sent = (
            command.location_id,
            command.product_id,
            command.qty_delta,
            command.reason.value,
            command.physical_count_id,
            command.note,
            command.authorized_by,
            times.occurred_at,
            times.recorded_at,
        )
        _require_same(key, stored[2:], sent)
        return AdjustmentRecorded(
            AdjustmentId(stored[0]), MovementId(stored[1]), replayed=True
        )

    def correct_movement(self, command: CorrectMovement) -> MovementRecorded:
        original = self._optional(_SELECT_ORIGINAL, (command.original_id,))
        if original is None:
            raise LookupError(f"o lançamento {command.original_id} não existe")
        times = command.times
        row = self._optional(
            _INSERT_CORRECTION,
            (
                original[0],
                original[1],
                command.qty_delta,
                times.occurred_at,
                times.recorded_at,
                command.idempotency_key,
                command.original_id,
            ),
        )
        if row is not None:
            return MovementRecorded(MovementId(row[0]), replayed=False)
        stored = self._one(_SELECT_CORRECTION, (command.idempotency_key,))
        sent = (
            "CORRECTION",
            command.original_id,
            command.qty_delta,
            times.occurred_at,
            times.recorded_at,
        )
        _require_same(command.idempotency_key, stored[1:], sent)
        return MovementRecorded(MovementId(stored[0]), replayed=True)

    def balance(
        self, location_id: LocationId, product_id: ProductId
    ) -> StockBalance | None:
        row = self._optional(_SELECT_BALANCE, (location_id, product_id))
        if row is None:
            return None
        return StockBalance(location_id, product_id, row[0], row[1])

    def count_divergence(self, count_id: CountId) -> CountDivergence:
        row = self._optional(_SELECT_DIVERGENCE, (count_id,))
        if row is None:
            raise LookupError(f"a contagem {count_id} não existe")
        return CountDivergence(count_id, row[0], row[1], row[2])

    def _replay_sale(self, command: RecordSale) -> SaleRecorded:
        header = self._one(_SELECT_SALE, (command.external_ref,))
        lines = self._connection.execute(_SELECT_SALE_LINES, (header[0],)).fetchall()
        times = command.times
        stored = (*header[1:], tuple(line[:4] for line in lines))
        sent = (
            command.location_id,
            command.channel.value,
            times.occurred_at,
            times.recorded_at,
            tuple(
                (line_no, line.product_id, line.qty, line.unit_price)
                for line_no, line in command.numbered_lines()
            ),
        )
        _require_same(command.external_ref, stored, sent)
        movement_ids = tuple(MovementId(line[4]) for line in lines)
        return SaleRecorded(SaleId(header[0]), movement_ids, replayed=True)

    def _insert_adjustment(self, command: RecordAdjustment) -> AdjustmentRecorded:
        adjustment = self._one(
            _INSERT_ADJUSTMENT,
            (
                command.reason.value,
                command.physical_count_id,
                command.note,
                command.authorized_by,
            ),
        )
        movement = self._one(
            _INSERT_ADJUSTMENT_MOVEMENT,
            (
                command.location_id,
                command.product_id,
                command.qty_delta,
                command.times.occurred_at,
                command.times.recorded_at,
                command.idempotency_key,
                adjustment[0],
            ),
        )
        return AdjustmentRecorded(
            AdjustmentId(adjustment[0]), MovementId(movement[0]), replayed=False
        )

    def _optional(self, query: str, params: tuple[Any, ...]) -> tuple[Any, ...] | None:
        return self._connection.execute(query, params).fetchone()

    def _one(self, query: str, params: tuple[Any, ...]) -> tuple[Any, ...]:
        row = self._optional(query, params)
        if row is None:
            raise LookupError("a consulta não devolveu nenhuma linha")
        return row
