"""Testes do domínio de compras: hash, comandos e item da política (sem banco)."""

import hashlib
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import TracebackType
from typing import Self
from unittest.mock import create_autospec

import pytest

from mercearia.purchasing.domain import (
    Alternative,
    AuthorKind,
    CreateProposal,
    DecideProposal,
    Decision,
    ProposalItem,
    ProposalStatus,
    item_from_policy,
)
from mercearia.purchasing.ports import PurchasingRepository
from mercearia.purchasing.service import PurchasingService
from mercearia.replenishment.forecast import DaySales
from mercearia.replenishment.packs import PackRule
from mercearia.replenishment.policy import LeadTime, PolicyParameters
from mercearia.replenishment.projection import Arrival
from mercearia.replenishment.review import PolicyRun, review_product
from mercearia.shared.types import (
    OfferId,
    PolicyRunId,
    ProductId,
    ProposalVersionId,
    StoreId,
    SupplierId,
)

CREATED_AT = datetime(2026, 1, 12, 17, 10, tzinfo=UTC)  # segunda D8, 14:10 local
WATER = ProductId(7)
ALFA_OFFER, BETA_OFFER = OfferId(11), OfferId(12)

ITEM = ProposalItem(WATER, ALFA_OFFER, packs=3, rationale="falta em D15")
PROPOSAL = CreateProposal(
    external_ref="PROP-D8-ALFA",
    store_id=StoreId(1),
    supplier_id=SupplierId(1),
    author_kind=AuthorKind.POLICY,
    author_ref="policy:rs-1",
    created_at=CREATED_AT,
    items=(ITEM,),
)


def test_hash_covers_line_product_offer_and_packs() -> None:
    expected = hashlib.sha256(b"1|7|11|3").hexdigest()

    assert PROPOSAL.content_hash == expected
    assert replace(PROPOSAL, items=(replace(ITEM, packs=2),)).content_hash != expected


def test_explanation_does_not_change_the_hash() -> None:
    reworded = replace(ITEM, rationale="outra explicação", assumptions="chega em D10")

    assert replace(PROPOSAL, items=(reworded,)).content_hash == PROPOSAL.content_hash


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"items": ()}, "pelo menos um item"),
        ({"items": (ITEM, replace(ITEM, offer_id=BETA_OFFER))}, "repetido"),
        ({"external_ref": " "}, "external_ref"),
        ({"author_ref": ""}, "author_ref"),
        ({"created_at": datetime(2026, 1, 12, 14, 10)}, "fuso"),
    ],
)
def test_invalid_proposal_is_refused(change: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(PROPOSAL, **change)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"packs": 0}, "pelo menos uma caixa"),
        ({"rationale": " "}, "rationale"),
        ({"alternatives": (Alternative(ALFA_OFFER, "a mesma"),)}, "alternativa"),
        (
            {
                "alternatives": (
                    Alternative(BETA_OFFER, "a"),
                    Alternative(BETA_OFFER, "b"),
                )
            },
            "alternativa",
        ),
    ],
)
def test_invalid_item_is_refused(change: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(ITEM, **change)  # type: ignore[arg-type]


def test_decision_needs_the_full_hash_and_who_decided() -> None:
    decision = DecideProposal(
        ProposalVersionId(1),
        PROPOSAL.content_hash,
        Decision.APPROVED,
        "marco",
        CREATED_AT,
    )

    with pytest.raises(ValueError, match="64 dígitos"):
        replace(decision, shown_hash=PROPOSAL.content_hash[:10])
    with pytest.raises(ValueError, match="decided_by"):
        replace(decision, decided_by=" ")


def _water_run(on_hand: int) -> PolicyRun:
    """O exemplo do plano: média de 4/dia, 18 na prateleira, 12 chegando em D9."""
    d8 = date(2026, 1, 12)
    history = [
        DaySales(d8 - timedelta(days=28 - n), 2 if n % 2 else 6, True)
        for n in range(28)
    ]
    return review_product(
        store_id=StoreId(1),
        product_id=WATER,
        supplier_id=SupplierId(1),
        computed_at=CREATED_AT,
        today=d8,
        parameters=PolicyParameters(7, 0.95),
        lead_time=LeadTime(2),
        history=history,
        on_hand_qty=on_hand,
        arrivals=[Arrival(d8 + timedelta(days=1), 12)],
    )


def test_policy_run_becomes_an_item_in_whole_packs() -> None:
    run = _water_run(on_hand=18)
    beta = Alternative(BETA_OFFER, "chega em D11, depois da Alfa")

    item = item_from_policy(run, PolicyRunId(5), ALFA_OFFER, PackRule(6), (beta,))

    assert item is not None
    assert (item.product_id, item.offer_id, item.packs) == (WATER, ALFA_OFFER, 3)
    assert item.policy_run_id == PolicyRunId(5)
    assert "3 caixa(s) = 18 un" in item.rationale
    assert item.rationale.endswith("falta prevista em 19/01")
    assert item.alternatives == (beta,)


def test_nothing_to_buy_gives_no_item() -> None:
    run = _water_run(on_hand=60)

    assert item_from_policy(run, PolicyRunId(5), ALFA_OFFER, PackRule(6)) is None


class FakeTransaction:
    """Transação em memória que só registra se houve commit."""

    def __init__(self) -> None:
        self.purchasing = create_autospec(PurchasingRepository, instance=True)
        self.committed = False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    def commit(self) -> None:
        self.committed = True


def test_service_commits_writes_and_not_reads() -> None:
    writing, reading = FakeTransaction(), FakeTransaction()
    reading.purchasing.version_status.return_value = ProposalStatus.APPROVED

    PurchasingService(lambda: writing).create_proposal(PROPOSAL)
    status = PurchasingService(lambda: reading).version_status(ProposalVersionId(1))

    writing.purchasing.create_proposal.assert_called_once_with(PROPOSAL)
    assert writing.committed
    assert (status, reading.committed) == (ProposalStatus.APPROVED, False)
