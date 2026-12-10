"""Propostas de ponta a ponta com o exemplo do plano, no banco do piloto.

Segunda-feira D8: a política pede água, a Alfa oferece R$ 2,20/un (chega em D10)
e a Beta R$ 2,05/un (chega em D11). A política propõe 3 fardos da Alfa, você
reduz para 2 fardos (versão 2) e aprova exatamente essa versão.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg
import pytest

from mercearia.infrastructure.db.purchasing_repository import (
    postgres_purchasing_transactions,
)
from mercearia.infrastructure.db.replenishment_repository import (
    postgres_replenishment_transactions,
)
from mercearia.infrastructure.db.sourcing_repository import (
    postgres_sourcing_transactions,
)
from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.purchasing.domain import (
    Alternative,
    AuthorKind,
    CreateProposal,
    DecideProposal,
    Decision,
    ProposalItem,
    ProposalStatus,
    ReviseProposal,
    item_from_policy,
)
from mercearia.purchasing.ports import VersionRecorded
from mercearia.purchasing.service import PurchasingService
from mercearia.replenishment.forecast import DaySales
from mercearia.replenishment.packs import PackRule
from mercearia.replenishment.policy import LeadTime, PolicyParameters
from mercearia.replenishment.projection import Arrival
from mercearia.replenishment.review import review_product
from mercearia.shared.errors import IdempotencyConflict
from mercearia.shared.types import (
    FactTime,
    OfferId,
    ProductId,
    StoreId,
    SupplierId,
    SupplierProductId,
)
from mercearia.sourcing.domain import (
    MessageDirection,
    OfferVerdict,
    RecordOffer,
    RecordSupplierMessage,
)
from mercearia.sourcing.service import SourcingService

pytestmark = pytest.mark.integration

ZONE = ZoneInfo("America/Sao_Paulo")
D8 = datetime(2026, 1, 12, 8, 0, tzinfo=ZONE)  # segunda-feira da revisão
D9, D10, D11 = date(2026, 1, 13), date(2026, 1, 14), date(2026, 1, 15)


@dataclass(frozen=True)
class Week:
    """O que já existe quando a proposta é montada: cálculo e duas ofertas."""

    store: StoreId
    alfa: SupplierId
    item: ProposalItem  # 3 fardos da Alfa, com a Beta como alternativa


@pytest.fixture
def week(run_conninfo: str) -> Week:
    with psycopg.connect(run_conninfo, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO core.store_clock (current_at) VALUES (%s)",
            (D8 + timedelta(hours=10),),
        )
        row = admin.execute(
            "SELECT s.id, p.id FROM core.stores AS s, core.products AS p"
            " WHERE s.code = 'LJ-001' AND p.sku = 'SIM-AGUA-1500'"
        ).fetchone()
        assert row is not None
        items = admin.execute(
            "SELECT s.code, s.id, sp.id FROM core.supplier_products AS sp"
            " JOIN core.suppliers AS s ON s.id = sp.supplier_id"
            " WHERE sp.product_id = %s",
            (row[1],),
        ).fetchall()
    store, water = StoreId(row[0]), ProductId(row[1])
    suppliers = {code: SupplierId(supplier) for code, supplier, _ in items}
    supplier_items = {code: SupplierProductId(item) for code, _, item in items}

    sourcing = SourcingService(postgres_sourcing_transactions(run_conninfo))

    def offer(code: str, unit_price: str, promised_on: date) -> OfferId:
        received = D8 + timedelta(hours=6)
        message = sourcing.record_message(
            RecordSupplierMessage(
                suppliers[code],
                MessageDirection.INBOUND,
                f"MSG-D8-{code}",
                f"R$ {unit_price}/un, entrega em {promised_on:%d/%m}",
                FactTime.at(received),
            )
        )
        return sourcing.record_offer(
            RecordOffer(
                supplier_product_id=supplier_items[code],
                source_message_id=message.message_id,
                unit_price=Decimal(unit_price),
                valid_until=received + timedelta(days=3),
                verdict=OfferVerdict.VALID,
                created_at=received + timedelta(minutes=5),
                promised_on=promised_on,
            )
        ).offer_id

    alfa_offer, beta_offer = (
        offer("FOR-ALFA", "2.20", D10),
        offer("FOR-BETA", "2.05", D11),
    )
    run = review_product(
        store_id=store,
        product_id=water,
        supplier_id=suppliers["FOR-ALFA"],
        computed_at=D8,
        today=D8.date(),
        parameters=PolicyParameters(7, 0.95),
        lead_time=LeadTime(2),
        history=[
            DaySales(D8.date() - timedelta(days=28 - n), 2 if n % 2 else 6, True)
            for n in range(28)
        ],
        on_hand_qty=18,
        arrivals=[Arrival(D9, 12)],
    )
    with postgres_replenishment_transactions(run_conninfo)() as transaction:
        run_id = transaction.replenishment.record_runs([run])[0]
        transaction.commit()
    item = item_from_policy(
        run,
        run_id,
        alfa_offer,
        PackRule(6),
        (Alternative(beta_offer, "R$ 0,15 mais barata, mas chega em D11"),),
    )
    assert item is not None
    return Week(store, suppliers["FOR-ALFA"], item)


def propose(service: PurchasingService, week: Week, packs: int = 3) -> VersionRecorded:
    return service.create_proposal(
        CreateProposal(
            external_ref="PROP-D8-FOR-ALFA",
            store_id=week.store,
            supplier_id=week.alfa,
            author_kind=AuthorKind.POLICY,
            author_ref="policy:rs-1",
            created_at=D8 + timedelta(hours=6, minutes=10),
            items=(replace(week.item, packs=packs),),
        )
    )


def revise(
    service: PurchasingService, week: Week, v1: VersionRecorded, packs: int = 2
) -> VersionRecorded:
    return service.revise_proposal(
        ReviseProposal(
            supersedes_version_id=v1.version_id,
            author_kind=AuthorKind.HUMAN,
            author_ref="marco",
            created_at=D8 + timedelta(hours=6, minutes=40),
            items=(replace(week.item, packs=packs),),
            note="2 fardos bastam até a próxima revisão",
        )
    )


def approve(
    service: PurchasingService,
    version: VersionRecorded,
    decision: Decision = Decision.APPROVED,
    shown_hash: str | None = None,
) -> None:
    service.decide(
        DecideProposal(
            proposal_version_id=version.version_id,
            shown_hash=shown_hash or version.content_hash,
            decision=decision,
            decided_by="marco",
            decided_at=D8 + timedelta(hours=7),
        )
    )


def test_plan_example_is_proposed_revised_and_approved(
    run_conninfo: str, week: Week
) -> None:
    service = PurchasingService(postgres_purchasing_transactions(run_conninfo))

    v1 = propose(service, week)
    v2 = revise(service, week, v1)
    approve(service, v2)

    with UnitOfWork(run_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        approved = uow.connection.execute(
            "SELECT code, version_no, subtotal_amount, freight_amount, total_amount"
            " FROM replenishment_view.proposal_versions"
            " WHERE proposal_version_id = %s",
            (v2.version_id,),
        ).fetchone()
        rationale = uow.connection.execute(
            "SELECT rationale FROM replenishment_view.proposal_item_lines"
            " WHERE proposal_version_id = %s",
            (v1.version_id,),
        ).fetchone()
    assert service.version_status(v1.version_id) is ProposalStatus.SUPERSEDED
    assert service.version_status(v2.version_id) is ProposalStatus.APPROVED
    # 2 fardos de 6 a R$ 2,20 = R$ 26,40, mais o frete de R$ 20 da Alfa.
    assert approved == (
        "PR-0001",
        2,
        Decimal("26.40"),
        Decimal("20.00"),
        Decimal("46.40"),
    )
    assert rationale is not None and "falta prevista em 19/01" in rationale[0]


def test_python_and_database_agree_on_the_hash(run_conninfo: str, week: Week) -> None:
    service = PurchasingService(postgres_purchasing_transactions(run_conninfo))
    v1 = propose(service, week)

    with psycopg.connect(run_conninfo) as admin:
        stored = admin.execute(
            "SELECT core.proposal_content_hash(%s)", (v1.version_id,)
        ).fetchone()

    assert stored == (v1.content_hash,)


def test_resending_proposal_revision_and_decision_changes_nothing(
    run_conninfo: str, week: Week
) -> None:
    service = PurchasingService(postgres_purchasing_transactions(run_conninfo))
    v1 = propose(service, week)
    v2 = revise(service, week, v1)
    approve(service, v2)

    assert propose(service, week) == replace(v1, replayed=True)
    assert revise(service, week, v1) == replace(v2, replayed=True)
    approve(service, v2)  # o mesmo clique de novo: nada muda
    with psycopg.connect(run_conninfo) as admin:
        counts = admin.execute(
            "SELECT (SELECT count(*) FROM core.proposals),"
            " (SELECT count(*) FROM core.proposal_versions),"
            " (SELECT count(*) FROM core.approval_decisions)"
        ).fetchone()
    assert counts == (1, 2, 1)


def test_same_key_with_other_content_is_a_conflict(
    run_conninfo: str, week: Week
) -> None:
    service = PurchasingService(postgres_purchasing_transactions(run_conninfo))
    v1 = propose(service, week)
    v2 = revise(service, week, v1)
    approve(service, v2)

    with pytest.raises(IdempotencyConflict, match="PROP-D8-FOR-ALFA"):
        propose(service, week, packs=4)
    with pytest.raises(IdempotencyConflict, match="revisão da versão"):
        revise(service, week, v1, packs=1)
    with pytest.raises(IdempotencyConflict, match="decisão da versão"):
        approve(service, v2, Decision.REJECTED)


def test_approval_must_match_the_shown_version(run_conninfo: str, week: Week) -> None:
    service = PurchasingService(postgres_purchasing_transactions(run_conninfo))
    v1 = propose(service, week)
    v2 = revise(service, week, v1)

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        approve(service, v2, shown_hash=v1.content_hash)  # viu a v1, mas a v2 mudou
    with pytest.raises(psycopg.errors.CheckViolation, match="substituída"):
        approve(service, v1)
    assert service.version_status(v2.version_id) is ProposalStatus.PENDING_APPROVAL
