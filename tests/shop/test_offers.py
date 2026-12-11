"""Private offers (core_pol, odc, oop) and global/prime-time offers (core_poe, dio)."""

from __future__ import annotations

import pytest

from empire_core.enums import CollectableKind
from empire_core.protocol.packet import Packet
from empire_core.shop import (
    CORE_OK_STATUS,
    CheckPrivateOfferDurationResponse,
    GlobalOfferScope,
    GlobalOfferType,
    PayPrivateOfferRequest,
    PayPrivateOfferResponse,
    PrivateOfferState,
)
from empire_core.state.manager import GameState
from tests.service_helpers import conn, make_client, xt_packet


def _special_offer_entry(
    offer_id: int = 9001,
    *,
    state: int = int(PrivateOfferState.OFFER_PENDING),
    remaining_seconds: int | None = 15 * 86400,
    rubies: int = 14999,
    button_type: str = "Btn_BestsellerShop_Christmas2024",
    panel_type: int = 6,
    teaser_id: str = "christmas_2024",
) -> dict:
    entry: dict = {
        "OID": offer_id,
        "OS": state,
        "OD": [
            {
                "costCurrencyPremium": rubies,
                "rewardComponents": [
                    {
                        "name": "standardReward",
                        "params": {
                            "U": [[649, 15000], [650, 15000], [277, 5000]],
                            "C1": [50000],
                            "OL": 1,
                        },
                    }
                ],
                "visualComponents": [
                    {
                        "name": "interfaceButton",
                        "params": {
                            "BT": button_type,
                            "PT": panel_type,
                            "TID": "offer_tooltip_winter",
                        },
                    },
                    {
                        "name": "questDialog",
                        "params": {
                            "DN": "CastlePrivatePrimeDayDynamicDialog",
                            "AS": 0,
                            "DC": {
                                "SID": "winter",
                                "TSID": teaser_id,
                                "TID": "dialog_specialOffer_title",
                                "STID": "dialog_specialOffer_subtitle",
                                "HL": [0, 1],
                            },
                        },
                    },
                ],
                "additionalComponents": [
                    {"name": "isOneTimeOffer", "params": {"OTO": 0}},
                ],
            }
        ],
    }
    if remaining_seconds is not None:
        entry["RS"] = remaining_seconds
    return entry


def test_core_pol_parses_with_status_10005_and_extracts_offer_details():
    state = GameState()
    packet = Packet.from_bytes(f"%xt%core_pol%1%{CORE_OK_STATUS}%[]%".encode())
    assert packet.command_id == "core_pol"
    assert packet.error_code == CORE_OK_STATUS

    state.update_from_packet("core_pol", [_special_offer_entry()], error_code=CORE_OK_STATUS)  # type: ignore[arg-type]

    offers = state.get_private_offers()
    assert list(offers) == [9001]
    offer = offers[9001]
    assert offer.offer_id == 9001
    assert offer.state is PrivateOfferState.OFFER_PENDING
    assert offer.rubies_cost == 14999
    assert offer.is_in_offers_overview is True
    assert offer.is_purchasable_with_oop is True
    assert offer.dialog_name == "CastlePrivatePrimeDayDynamicDialog"
    assert offer.active_dialog is not None
    assert offer.active_dialog.teaser_asset_key == "PivatePrimeDayDynamicDialog_TeaserImage_christmas_2024"
    assert offer.active_dialog.title_id == "dialog_specialOffer_title"
    assert offer.interface_button is not None
    assert offer.interface_button.button_type == "Btn_BestsellerShop_Christmas2024"
    assert len(offer.rewards) == 4
    assert offer.rewards[0].amount == 15000
    assert offer.rewards[-1].kind is CollectableKind.COINS
    assert offer.rewards[-1].amount == 50000
    assert offer.remaining_seconds() > 14 * 86400
    assert state.get_private_offers_last_updated() is not None


def test_core_pol_ignores_error_status_and_removes_finished_offers():
    state = GameState()
    state.update_from_packet("core_pol", [_special_offer_entry(9001)], error_code=10006)  # type: ignore[arg-type]
    assert state.get_private_offers() == {}

    state.update_from_packet("core_pol", [_special_offer_entry(9001)], error_code=0)  # type: ignore[arg-type]
    assert 9001 in state.get_private_offers()

    # Transition to OFFER_SUCCEEDED removes it from active offers
    state.update_from_packet(
        "core_pol",
        [{"OID": 9001, "OS": int(PrivateOfferState.OFFER_SUCCEEDED)}],  # type: ignore[arg-type]
        error_code=CORE_OK_STATUS,
    )
    assert state.get_private_offers() == {}


def test_odc_updates_offer_duration():
    state = GameState()
    state.update_from_packet("core_pol", [_special_offer_entry(9001, remaining_seconds=100)], error_code=CORE_OK_STATUS)  # type: ignore[arg-type]
    client = make_client({"odc": xt_packet("odc", {"OID": 9001, "RS": 3600})}, state=state)

    reply = client.shop.check_private_offer_duration(9001)
    assert isinstance(reply, CheckPrivateOfferDurationResponse)
    assert reply.offer_id == 9001
    assert reply.remaining_seconds == 3600

    state.update_from_packet("odc", {"OID": 9001, "RS": 3600})
    offer = state.get_private_offer(9001)
    assert offer is not None
    assert 3500 < offer.remaining_seconds() <= 3600


def test_global_offers_from_core_poe_and_dio():
    state = GameState()
    state.update_from_packet(
        "core_poe",
        {"type": 1, "bonusPremium": 200, "bonusStandard": 0, "remainingTime": 600, "duration": 1800, "isTimeless": 0},
    )
    state.update_from_packet(
        "core_poe",
        {"type": 0, "bonusPremium": 150, "bonusStandard": 0, "typeId": 3, "remainingTime": 900, "duration": 900},
    )
    state.update_from_packet("dio", {"T": 14, "RT": 300, "DP": 25})

    global_offers = state.get_global_offers()
    assert len(global_offers) == 3
    assert global_offers[0].offer_type is GlobalOfferType.SKIP_DISCOUNT
    assert global_offers[0].bonus_premium == 25
    assert global_offers[1].offer_type is GlobalOfferType.GLOBAL_PRIME_TIME
    assert global_offers[1].scope is GlobalOfferScope.GLOBAL
    assert global_offers[1].bonus_premium == 200
    assert global_offers[2].offer_type is GlobalOfferType.PRIVATE_PRIME_TIME
    assert global_offers[2].scope is GlobalOfferScope.PRIVATE

    # SOE with remainingTime <= 0 clears global prime time
    state.update_from_packet("core_poe", {"type": 1, "bonusPremium": 200, "bonusStandard": 0, "remainingTime": 0})
    assert len(state.get_global_offers()) == 2


def test_pay_private_offer_enforces_ruby_consent_and_payload_format():
    payload = PayPrivateOfferRequest(offer_id=9001, option_indices=[0]).to_payload()
    assert payload == {"OID": 9001, "C": 1, "ODI": [0]}

    state = GameState()
    state.update_from_packet("core_pol", [_special_offer_entry(9001, rubies=14999)], error_code=CORE_OK_STATUS)  # type: ignore[arg-type]
    client = make_client({"oop": xt_packet("oop", {})}, state=state)

    with pytest.raises(ValueError, match="costs 14999 rubies"):
        client.shop.pay_private_offer(9001)

    reply = client.shop.pay_private_offer(9001, spend_rubies=True)
    assert isinstance(reply, PayPrivateOfferResponse)
    assert conn(client).request_payloads == [("oop", {"OID": 9001, "C": 1, "ODI": [0]})]


def test_pay_free_private_offer_without_spend_rubies():
    state = GameState()
    state.update_from_packet("core_pol", [_special_offer_entry(9002, rubies=0)], error_code=CORE_OK_STATUS)  # type: ignore[arg-type]
    client = make_client({"oop": xt_packet("oop", {})}, state=state)

    reply = client.shop.pay_private_offer(9002, spend_rubies=False)
    assert isinstance(reply, PayPrivateOfferResponse)
    assert conn(client).request_payloads == [("oop", {"OID": 9002, "C": 1, "ODI": [0]})]
