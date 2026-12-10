"""Propostas versionadas e a decisão presa à versão: regras do banco e acesso."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from tests.integration.helpers import Shelf

pytestmark = pytest.mark.integration

Connection = psycopg.Connection[TupleRow]

REPLIED_AT = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)  # antes do relógio dos testes
VERSION_AT = REPLIED_AT + timedelta(hours=1)
DECIDED_AT = REPLIED_AT + timedelta(hours=2)
VALID_UNTIL = datetime(2027, 3, 1, tzinfo=UTC)  # depois do relógio dos testes

Item = tuple[int, int, int]  # produto, oferta, caixas


def _id(connection: Connection, query: str, *params: object) -> int:
    row = connection.execute(query, params).fetchone()
    assert row is not None
    new_id: int = row[0]
    return new_id


def content_hash(items: list[Item]) -> str:
    """O mesmo texto que core.proposal_content_hash: linha|produto|oferta|caixas."""
    lines = (f"{n}|{p}|{o}|{k}" for n, (p, o, k) in enumerate(items, start=1))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


@dataclass(frozen=True)
class Shop:
    """Loja e água com dois fornecedores, cada um com uma resposta recebida."""

    store_id: int
    water: int
    juice: int
    alfa: int
    beta: int
    alfa_water: int  # supplier_products: caixa de 6
    alfa_juice: int
    beta_water: int
    alfa_reply: int  # supplier_messages recebidas
    beta_reply: int


@pytest.fixture
def shop(admin: Connection, shelf: Shelf) -> Shop:
    tag = shelf.tag
    row = admin.execute(
        "SELECT l.store_id, p.category_id FROM core.locations AS l, core.products AS p"
        " WHERE l.id = %s AND p.id = %s",
        (shelf.location_id, shelf.product_id),
    ).fetchone()
    assert row is not None
    store_id, category_id = row
    juice = _id(
        admin,
        "INSERT INTO core.products (sku, name, category_id, shelf_life_days)"
        " VALUES (%s, 'Suco de teste', %s, 365) RETURNING id",
        f"SIM-{tag}-SUCO",
        category_id,
    )
    suppliers = {}
    for code, (minimum, freight, free) in {
        "ALFA": ("150.00", "20.00", "300.00"),
        "BETA": ("0.00", "25.00", None),
    }.items():
        suppliers[code] = _id(
            admin,
            "INSERT INTO core.suppliers (code, name, status, registered_at)"
            " VALUES (%s, %s, 'ACTIVE', %s) RETURNING id",
            f"FOR-{tag}-{code}",
            f"Fornecedor {code}",
            REPLIED_AT - timedelta(days=30),
        )
        admin.execute(
            "INSERT INTO core.supplier_terms (supplier_id, valid_from,"
            " lead_time_days, lead_time_basis, min_order_amount, freight_amount,"
            " free_freight_threshold) VALUES (%s, %s, 2, 'CALENDAR', %s, %s, %s)",
            (suppliers[code], REPLIED_AT - timedelta(days=30), minimum, freight, free),
        )

    def item(supplier: int, product: int, sku: str) -> int:
        return _id(
            admin,
            "INSERT INTO core.supplier_products"
            " (supplier_id, product_id, supplier_sku, pack_size, min_order_packs)"
            " VALUES (%s, %s, %s, 6, 1) RETURNING id",
            supplier,
            product,
            f"{sku}-{tag}",
        )

    def reply(supplier: int) -> int:
        return _id(
            admin,
            "INSERT INTO core.supplier_messages (supplier_id, direction,"
            " external_message_id, body, occurred_at, recorded_at)"
            " VALUES (%s, 'INBOUND', %s, 'resposta', %s, %s) RETURNING id",
            supplier,
            f"MSG-{uuid4().hex[:10]}",
            REPLIED_AT,
            REPLIED_AT,
        )

    return Shop(
        store_id=store_id,
        water=shelf.product_id,
        juice=juice,
        alfa=suppliers["ALFA"],
        beta=suppliers["BETA"],
        alfa_water=item(suppliers["ALFA"], shelf.product_id, "A-AGUA"),
        alfa_juice=item(suppliers["ALFA"], juice, "A-SUCO"),
        beta_water=item(suppliers["BETA"], shelf.product_id, "B-AGUA"),
        alfa_reply=reply(suppliers["ALFA"]),
        beta_reply=reply(suppliers["BETA"]),
    )


def offer(
    connection: Connection,
    supplier_product: int,
    message: int,
    unit_price: str = "2.2000",
    **changes: object,
) -> int:
    columns: dict[str, object] = {
        "supplier_product_id": supplier_product,
        "source_message_id": message,
        "unit_price": Decimal(unit_price),
        "valid_until": VALID_UNTIL,
        "verdict": "VALID",
        "created_at": REPLIED_AT + timedelta(minutes=5),
    } | changes
    names = ", ".join(columns)
    values = ", ".join(f"%({name})s" for name in columns)
    row = connection.execute(
        f"INSERT INTO core.offers ({names}) VALUES ({values}) RETURNING id", columns
    ).fetchone()
    assert row is not None
    offer_id: int = row[0]
    return offer_id


@dataclass(frozen=True)
class Version:
    proposal_id: int
    version_id: int
    content_hash: str


def propose(
    connection: Connection,
    shop: Shop,
    items: list[Item],
    *,
    supplier: int | None = None,
    proposal_id: int | None = None,
    supersedes: Version | None = None,
    version_no: int | None = None,
    stated_hash: str | None = None,
    policy_run_id: int | None = None,
    created_at: datetime = VERSION_AT,
) -> Version:
    """Grava proposta (se nova), versão e itens numa transação só."""
    with connection.transaction():
        if proposal_id is None:
            proposal_id = _id(
                connection,
                "INSERT INTO core.proposals (external_ref, store_id, supplier_id,"
                " created_at) VALUES (%s, %s, %s, %s) RETURNING id",
                f"PROP-{uuid4().hex[:10]}",
                shop.store_id,
                supplier or shop.alfa,
                created_at,
            )
        stated = stated_hash or content_hash(items)
        version_id = _id(
            connection,
            "INSERT INTO core.proposal_versions (proposal_id, version_no,"
            " supersedes_version_id, author_kind, author_ref, content_hash,"
            " created_at) VALUES (%s, %s, %s, 'POLICY', 'policy:rs-1', %s, %s)"
            " RETURNING id",
            proposal_id,
            version_no or (2 if supersedes else 1),
            supersedes.version_id if supersedes else None,
            stated,
            created_at,
        )
        for line_no, (product, offer_id, packs) in enumerate(items, start=1):
            connection.execute(
                "INSERT INTO core.proposal_items (proposal_version_id, line_no,"
                " product_id, offer_id, policy_run_id, proposed_packs, rationale)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'falta em D15')",
                (version_id, line_no, product, offer_id, policy_run_id, packs),
            )
    return Version(proposal_id, version_id, stated)


def decide(
    connection: Connection,
    version: Version,
    decision: str = "APPROVED",
    *,
    shown_hash: str | None = None,
    decided_at: datetime = DECIDED_AT,
) -> None:
    connection.execute(
        "INSERT INTO core.approval_decisions (proposal_version_id,"
        " approved_content_hash, decision, decided_by, decided_at)"
        " VALUES (%s, %s, %s, 'marco', %s)",
        (version.version_id, shown_hash or version.content_hash, decision, decided_at),
    )


def status(connection: Connection, version: Version) -> str:
    row = connection.execute(
        "SELECT status FROM core.proposal_version_status"
        " WHERE proposal_version_id = %s",
        (version.version_id,),
    ).fetchone()
    assert row is not None
    found: str = row[0]
    return found


def test_domain_records_a_proposal_and_the_agent_sees_totals(
    database_conninfo: str, admin: Connection, shop: Shop
) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    beta = offer(admin, shop.beta_water, shop.beta_reply, "2.0500")
    with UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow:
        version = propose(uow.connection, shop, [(shop.water, alfa, 3)])
        uow.connection.execute(
            "INSERT INTO core.proposal_item_alternatives"
            " (proposal_item_id, offer_id, reason_not_chosen)"
            " SELECT id, %s, 'chega depois da Alfa' FROM core.proposal_items"
            " WHERE proposal_version_id = %s",
            (beta, version.version_id),
        )
        uow.commit()

    with UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        header = uow.connection.execute(
            "SELECT code, status, subtotal_amount, freight_amount, total_amount,"
            " meets_min_order FROM replenishment_view.proposal_versions"
            " WHERE proposal_version_id = %s",
            (version.version_id,),
        ).fetchone()
        line = uow.connection.execute(
            "SELECT qty, unit_price, line_amount"
            " FROM replenishment_view.proposal_item_lines"
            " WHERE proposal_version_id = %s",
            (version.version_id,),
        ).fetchone()

    # 3 fardos de 6 a R$ 2,20: R$ 39,60, abaixo do mínimo da Alfa (R$ 150) e com frete.
    assert header == (
        f"PR-{version.proposal_id:04d}",
        "PENDING_APPROVAL",
        Decimal("39.60"),
        Decimal("20.00"),
        Decimal("59.60"),
        False,
    )
    assert line == (18, Decimal("2.2000"), Decimal("39.60"))


def test_free_freight_above_the_suppliers_threshold(
    admin: Connection, shop: Shop
) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    version = propose(admin, shop, [(shop.water, alfa, 23)])  # 138 un = R$ 303,60

    totals = admin.execute(
        "SELECT subtotal_amount, freight_amount, total_amount, meets_min_order"
        " FROM core.proposal_version_totals WHERE proposal_version_id = %s",
        (version.version_id,),
    ).fetchone()

    assert totals == (Decimal("303.60"), Decimal("0"), Decimal("303.60"), True)


def test_version_hash_must_match_its_items(admin: Connection, shop: Shop) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)

    with pytest.raises(errors.CheckViolation, match="não batem com o hash"):
        propose(admin, shop, [(shop.water, alfa, 3)], stated_hash="0" * 64)


def test_version_without_items_is_refused(admin: Connection, shop: Shop) -> None:
    with pytest.raises(errors.CheckViolation, match="não batem com o hash"):
        propose(admin, shop, [], stated_hash=content_hash([(shop.water, 1, 3)]))


def test_item_added_later_breaks_the_approved_content(
    admin: Connection, shop: Shop
) -> None:
    alfa_water = offer(admin, shop.alfa_water, shop.alfa_reply)
    alfa_juice = offer(admin, shop.alfa_juice, shop.alfa_reply)
    version = propose(admin, shop, [(shop.water, alfa_water, 3)])

    with (
        pytest.raises(errors.CheckViolation, match="não batem com o hash"),
        admin.transaction(),
    ):
        admin.execute(
            "INSERT INTO core.proposal_items (proposal_version_id, line_no,"
            " product_id, offer_id, proposed_packs, rationale)"
            " VALUES (%s, 2, %s, %s, 1, 'acrescentado depois')",
            (version.version_id, shop.juice, alfa_juice),
        )


def test_edit_creates_the_next_version_and_supersedes_the_first(
    admin: Connection, shop: Shop
) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    v1 = propose(admin, shop, [(shop.water, alfa, 3)])

    v2 = propose(
        admin, shop, [(shop.water, alfa, 2)], proposal_id=v1.proposal_id, supersedes=v1
    )

    assert v2.content_hash != v1.content_hash
    assert (status(admin, v1), status(admin, v2)) == ("SUPERSEDED", "PENDING_APPROVAL")


def test_approval_needs_the_hash_that_was_shown(admin: Connection, shop: Shop) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    version = propose(admin, shop, [(shop.water, alfa, 3)])

    with pytest.raises(errors.ForeignKeyViolation):
        decide(admin, version, shown_hash=content_hash([(shop.water, alfa, 2)]))
    decide(admin, version)

    assert status(admin, version) == "APPROVED"


def test_superseded_version_cannot_be_decided(admin: Connection, shop: Shop) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    v1 = propose(admin, shop, [(shop.water, alfa, 3)])
    propose(
        admin, shop, [(shop.water, alfa, 2)], proposal_id=v1.proposal_id, supersedes=v1
    )

    with pytest.raises(
        errors.CheckViolation, match="substituída não pode ser decidida"
    ):
        decide(admin, v1)


def test_decided_version_cannot_be_superseded(admin: Connection, shop: Shop) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    v1 = propose(admin, shop, [(shop.water, alfa, 3)])
    decide(admin, v1, "REJECTED")

    with pytest.raises(errors.CheckViolation, match="já decidida"):
        propose(
            admin,
            shop,
            [(shop.water, alfa, 2)],
            proposal_id=v1.proposal_id,
            supersedes=v1,
        )
    assert status(admin, v1) == "REJECTED"


def test_versions_form_a_single_line(admin: Connection, shop: Shop) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    v1 = propose(admin, shop, [(shop.water, alfa, 3)])
    other = propose(admin, shop, [(shop.water, alfa, 4)])
    propose(
        admin, shop, [(shop.water, alfa, 2)], proposal_id=v1.proposal_id, supersedes=v1
    )

    with pytest.raises(errors.CheckViolation, match="seguir a anterior"):
        propose(
            admin,
            shop,
            [(shop.water, alfa, 1)],
            proposal_id=v1.proposal_id,
            supersedes=other,
        )
    with pytest.raises(errors.UniqueViolation):
        propose(
            admin,
            shop,
            [(shop.water, alfa, 5)],
            proposal_id=v1.proposal_id,
            supersedes=v1,
        )


MakeOffer = Callable[[Connection, Shop], int]


def _other_supplier(admin: Connection, shop: Shop) -> int:
    return offer(admin, shop.beta_water, shop.beta_reply)


def _ambiguous(admin: Connection, shop: Shop) -> int:
    return offer(
        admin,
        shop.alfa_water,
        shop.alfa_reply,
        verdict="AMBIGUOUS",
        verdict_notes="caixa?",
    )


def _superseded(admin: Connection, shop: Shop) -> int:
    first = offer(admin, shop.alfa_water, shop.alfa_reply)
    newer_reply = _id(
        admin,
        "INSERT INTO core.supplier_messages (supplier_id, direction,"
        " external_message_id, body, occurred_at, recorded_at)"
        " VALUES (%s, 'INBOUND', %s, 'novo preço', %s, %s) RETURNING id",
        shop.alfa,
        f"MSG-{uuid4().hex[:10]}",
        REPLIED_AT,
        REPLIED_AT,
    )
    offer(admin, shop.alfa_water, newer_reply, "2.1000", supersedes_offer_id=first)
    return first


def _expired_before_the_version(admin: Connection, shop: Shop) -> int:
    return offer(
        admin,
        shop.alfa_water,
        shop.alfa_reply,
        valid_until=VERSION_AT - timedelta(minutes=1),
    )


@pytest.mark.parametrize(
    ("make_offer", "message"),
    [
        (_other_supplier, "outro produto ou fornecedor"),
        (_ambiguous, "válida e não substituída"),
        (_superseded, "válida e não substituída"),
        (_expired_before_the_version, "já tinha vencido"),
    ],
)
def test_item_needs_a_valid_current_offer_of_the_proposal_supplier(
    admin: Connection, shop: Shop, make_offer: MakeOffer, message: str
) -> None:
    offer_id = make_offer(admin, shop)

    with pytest.raises(errors.CheckViolation, match=message):
        propose(admin, shop, [(shop.water, offer_id, 3)])


def test_item_policy_run_must_be_of_the_same_product(
    admin: Connection, shop: Shop
) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    run_id = _id(
        admin,
        "INSERT INTO core.policy_runs (store_id, product_id, supplier_id,"
        " policy_version, computed_at, review_period_days, service_level, z_value,"
        " demand_window_days, available_days, mean_daily_demand, std_daily_demand,"
        " lead_time_days, lead_time_std_days, safety_stock, target_level,"
        " on_hand_qty, on_order_qty, committed_qty, inventory_position,"
        " net_need_qty, lost_units_if_wait)"
        " VALUES (%s, %s, %s, 'rs-1', %s, 7, 0.95, 1.6449, 28, 28, 4, 1.8, 2, 0,"
        " 8.8822, 45, 18, 12, 0, 30, 15, 0) RETURNING id",
        shop.store_id,
        shop.juice,  # cálculo do suco, usado num item de água
        shop.alfa,
        REPLIED_AT,
    )

    with pytest.raises(errors.CheckViolation, match="cálculo da política"):
        propose(admin, shop, [(shop.water, alfa, 3)], policy_run_id=run_id)


def test_expired_offer_can_be_rejected_but_not_approved(
    admin: Connection, shop: Shop
) -> None:
    short = offer(
        admin,
        shop.alfa_water,
        shop.alfa_reply,
        valid_until=VERSION_AT + timedelta(minutes=30),  # vence antes da decisão
    )
    version = propose(admin, shop, [(shop.water, short, 3)])

    with pytest.raises(errors.CheckViolation, match="oferta vencida"):
        decide(admin, version)
    decide(admin, version, "REJECTED")

    assert status(admin, version) == "REJECTED"


def test_alternative_must_be_another_offer_of_the_same_product(
    admin: Connection, shop: Shop
) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    version = propose(admin, shop, [(shop.water, alfa, 3)])

    with pytest.raises(errors.CheckViolation, match="outra oferta do mesmo produto"):
        admin.execute(
            "INSERT INTO core.proposal_item_alternatives"
            " (proposal_item_id, offer_id, reason_not_chosen)"
            " SELECT id, offer_id, 'a mesma' FROM core.proposal_items"
            " WHERE proposal_version_id = %s",
            (version.version_id,),
        )


def test_proposal_records_cannot_be_changed(admin: Connection, shop: Shop) -> None:
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    version = propose(admin, shop, [(shop.water, alfa, 3)])
    decide(admin, version)

    for statement in (
        "UPDATE core.proposal_items SET proposed_packs = 9"
        " WHERE proposal_version_id = %s",
        "DELETE FROM core.approval_decisions WHERE proposal_version_id = %s",
        "UPDATE core.proposal_versions SET note = 'x' WHERE id = %s",
    ):
        with pytest.raises(errors.RestrictViolation, match="imutável"):
            admin.execute(statement, (version.version_id,))


def test_replenishment_agent_cannot_decide(database_conninfo: str) -> None:
    with (
        UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow,
        pytest.raises(errors.InsufficientPrivilege),
    ):
        uow.connection.execute(
            "INSERT INTO core.approval_decisions (proposal_version_id,"
            " approved_content_hash, decision, decided_by, decided_at)"
            " VALUES (1, %s, 'APPROVED', 'agente', now())",
            ("0" * 64,),
        )


def test_revision_waits_for_a_decision_in_progress(
    database_conninfo: str, admin: Connection, shop: Shop
) -> None:
    """Decidir e revisar a mesma versão ao mesmo tempo: a segunda espera a primeira."""
    alfa = offer(admin, shop.alfa_water, shop.alfa_reply)
    v1 = propose(admin, shop, [(shop.water, alfa, 3)])
    revision: list[Item] = [(shop.water, alfa, 2)]

    with (
        psycopg.connect(database_conninfo) as deciding,
        psycopg.connect(database_conninfo, autocommit=True) as revising,
    ):
        decide(deciding, v1)  # decisão aberta, ainda sem COMMIT: v1 fica travada
        revising.execute("SET lock_timeout = '300ms'")
        with pytest.raises(errors.LockNotAvailable):
            propose(revising, shop, revision, proposal_id=v1.proposal_id, supersedes=v1)
        deciding.commit()

        with pytest.raises(errors.CheckViolation, match="já decidida"):
            propose(revising, shop, revision, proposal_id=v1.proposal_id, supersedes=v1)
