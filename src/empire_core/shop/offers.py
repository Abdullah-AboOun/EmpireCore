"""
Private offers (``core_pol``, ``odc``, ``oop``) and global/prime-time offers (``core_poe``, ``dio``).

Commands:
- core_pol: pushed list of active/updated private offers (status 0 or 10005)
- odc: check/update a private offer's remaining duration
- oop: purchase/accept a private offer option (coins, rubies, resources or free)
- core_poe: pushed global or private Prime Time / in-game discount offer
- dio: pushed dynamic private offer (e.g. skip discount)
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from enum import IntEnum, StrEnum
from typing import Any, ClassVar

from pydantic import ConfigDict, Field

from empire_core.gamedata import Collectable, EnumOrInt
from empire_core.protocol.base import BaseRequest, BaseResponse, EmpireModel
from empire_core.protocol.js import ClientInt, js_int, js_number_or_none, js_parse_int, js_string, js_truthy

CORE_OK_STATUS = 10005
"""``CoreErrorIdConstants.OK`` (dll): core framework success status accepted by ``POLCommand`` alongside 0."""

OFFERS_OVERVIEW_PANEL_TYPE = 6
"""``CastleStatusPanel.BAR_ACTION_PANEL_LEFT``: the Offers Overview status bar."""

BESTSELLER_DIALOG_NAME = "CastlePrivateBestsellerShopDialog"
"""Private offer dialog name excluded from Offers Overview status icons by ``OfferDescriptionVisualInterfaceButton``."""


def _now(now: float | None) -> float:
    return time.monotonic() if now is None else now


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _int_tuple(value: Any) -> tuple[int, ...]:
    if isinstance(value, list):
        return tuple(js_int(item) for item in value if item is not None)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return (int(value),)
    return ()


def _opt_str(value: Any) -> str | None:
    if value is None or value == "":
        return None
    text = js_string(value)
    return text if text else None


class PrivateOfferState(IntEnum):
    """
    Lifecycle state of a private offer.

    Client: ``PrivateOfferStateEnum`` (Game.bundle)
    """

    PRECONDITION = 10
    QUEST_PENDING = 21
    QUEST_STARTED = 22
    OFFER_READY = 40
    OFFER_PENDING = 41
    ITERATION_SUCCEEDED = 50
    ITERATION_FAILED = 51
    OFFER_SUCCEEDED = 200
    OFFER_ACCEPTED = 240
    OFFER_CANCELED = 400
    CANCELED_BY_ABTEST = 401
    PRECONDITION_FAILED = 410
    QUEST_REJECTED = 421
    QUEST_FAILED = 422
    QUEST_EXPIRED = 423
    OFFER_REJECTED = 441
    OFFER_FAILED = 442
    OFFER_EXPIRED = 443
    REWARD_FAILED = 444

    @property
    def is_failed(self) -> bool:
        """Whether the offer ended in a failed state (``PrivateOfferStateEnum.isFailedState``)."""
        return self in _FAILED_STATES

    @property
    def is_finished(self) -> bool:
        """Whether the client removes the offer from ``_activeOffers`` (``PrivateOfferStateEnum.isFinishedState``)."""
        return self.is_failed or self in (PrivateOfferState.OFFER_SUCCEEDED, PrivateOfferState.ITERATION_SUCCEEDED)

    @property
    def is_visible_in_ui(self) -> bool:
        """Whether ``OfferDescriptionVisualInterfaceButton`` shows the offer's status icon."""
        return self in _VISIBLE_UI_STATES


_FAILED_STATES = frozenset(
    {
        PrivateOfferState.PRECONDITION_FAILED,
        PrivateOfferState.QUEST_REJECTED,
        PrivateOfferState.QUEST_FAILED,
        PrivateOfferState.QUEST_EXPIRED,
        PrivateOfferState.OFFER_REJECTED,
        PrivateOfferState.OFFER_FAILED,
        PrivateOfferState.OFFER_EXPIRED,
        PrivateOfferState.CANCELED_BY_ABTEST,
        PrivateOfferState.OFFER_CANCELED,
        PrivateOfferState.ITERATION_FAILED,
    }
)

_VISIBLE_UI_STATES = frozenset(
    {
        PrivateOfferState.QUEST_PENDING,
        PrivateOfferState.QUEST_STARTED,
        PrivateOfferState.OFFER_READY,
        PrivateOfferState.OFFER_PENDING,
    }
)


class GlobalOfferScope(StrEnum):
    """Scope of a global/prime-time offer (``GlobalOfferScopeEnum``)."""

    GLOBAL = "global"
    PRIVATE = "private"


class GlobalOfferType(IntEnum):
    """Type of a global/prime-time offer (``PremiumConst`` and ``CastleGlobalOfferData``)."""

    GLOBAL_PRIME_TIME = 0
    SPECIAL_INGAME_OFFER = 1
    REGISTER_BONUS = 2
    TIME_CHALLENGE = 10
    DECORATION = 11
    BRAND = 12
    PRIVATE_PRIME_TIME = 13
    SKIP_DISCOUNT = 14


class PrivateOfferResourceCost(EmpireModel):
    """Resource cost from ``costEmpireResources`` (``OfferDescriptionCostResources``)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    wood: int = 0
    stone: int = 0
    food: int = 0
    coal: int = 0
    oil: int = 0
    glass: int = 0

    @classmethod
    def from_raw(cls, raw: Any) -> PrivateOfferResourceCost | None:
        if not isinstance(raw, list) or not raw:
            return None
        values = [js_int(raw[i]) if i < len(raw) else 0 for i in range(6)]
        if not any(values):
            return None
        return cls(
            wood=values[0],
            stone=values[1],
            food=values[2],
            coal=values[3],
            oil=values[4],
            glass=values[5],
        )


class PrivateOfferVisualButton(EmpireModel):
    """Status bar icon configuration (``OfferDescriptionVisualInterfaceButton``)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    button_type: str = ""
    panel_type: int = 0
    tooltip_id: str | None = None
    offer_style: int = 0

    @classmethod
    def from_params(cls, params: Any) -> PrivateOfferVisualButton:
        data = _dict(params)
        return cls(
            button_type=js_string(data.get("BT")) if data.get("BT") is not None else "",
            panel_type=js_int(data.get("PT")),
            tooltip_id=_opt_str(data.get("TID")),
            offer_style=1 if js_truthy(data.get("OS")) else 0,
        )


class PrivateOfferDialog(EmpireModel):
    """Dialog configuration for a private offer visual component (``offerDialog``, ``questDialog``, etc.)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    kind: str
    dialog_name: str = ""
    auto_show: bool = True
    skin_id: str | None = None
    teaser_image_id: str | None = None
    title_id: str | None = None
    subtitle_id: str | None = None
    highlight_indices: tuple[int, ...] = ()
    real_money_mode: int | None = None
    real_money_amount: int | float | str | None = None
    customization: dict[str, Any] = Field(default_factory=dict)

    @property
    def teaser_asset_key(self) -> str | None:
        """Versioned item asset key used by ``CastlePrivatePrimeDayOfferDynamicDialog``."""
        if not self.teaser_image_id:
            return None
        return f"PivatePrimeDayDynamicDialog_TeaserImage_{self.teaser_image_id}"

    @classmethod
    def from_params(cls, kind: str, params: Any) -> PrivateOfferDialog:
        data = _dict(params)
        dc = _dict(data.get("DC"))
        rm = _dict(dc.get("RM"))
        rm_mode = js_parse_int(rm.get("T")) if rm.get("T") is not None else None
        rm_amount = rm.get("A")
        if isinstance(rm_amount, bool) or not isinstance(rm_amount, int | float | str):
            rm_amount = None
        return cls(
            kind=kind,
            dialog_name=js_string(data.get("DN")) if data.get("DN") is not None else "",
            auto_show=True if data.get("AS") is None else js_truthy(data.get("AS")),
            skin_id=_opt_str(dc.get("SID")),
            teaser_image_id=_opt_str(dc.get("TSID")),
            title_id=_opt_str(dc.get("TID")),
            subtitle_id=_opt_str(dc.get("STID")),
            highlight_indices=_int_tuple(dc.get("HL")),
            real_money_mode=rm_mode,
            real_money_amount=rm_amount,
            customization=dict(dc),
        )


class PrivateOfferOption(EmpireModel):
    """One offer description entry in ``OD`` (index 0 for standard offers, 0..2 for multi-chest offers)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    index: int = 0
    coins_cost: int | None = None
    rubies_cost: int | None = None
    resource_cost: PrivateOfferResourceCost | None = None
    additional_costs: tuple[Collectable, ...] = ()
    euro_amount: float | None = None
    auto_accept: bool = False
    rewards: tuple[Collectable, ...] = ()
    rewards_overload: bool = False
    interface_button: PrivateOfferVisualButton | None = None
    offer_dialog: PrivateOfferDialog | None = None
    quest_dialog: PrivateOfferDialog | None = None
    quest_accept_dialog: PrivateOfferDialog | None = None
    finish_dialog: PrivateOfferDialog | None = None
    failed_dialog: PrivateOfferDialog | None = None
    hide_event_ids: tuple[int, ...] = ()
    sub_offer_discount: int | None = None
    sub_offer_old_cost: int | None = None
    package_ids: tuple[int, ...] = ()
    prime_sale_wod_ids: tuple[int, ...] = ()
    prime_sale_discount: int | None = None
    is_timeless: bool = False
    timeless_total_seconds: int = 0
    is_one_time_offer: bool = False

    @classmethod
    def from_raw(cls, index: int, entry: Any) -> PrivateOfferOption:
        data = _dict(entry)
        coins_cost = (
            js_int(data["costCurrencyNormal"])
            if "costCurrencyNormal" in data and data["costCurrencyNormal"] is not None
            else None
        )
        rubies_cost = (
            js_int(data["costCurrencyPremium"])
            if "costCurrencyPremium" in data and data["costCurrencyPremium"] is not None
            else None
        )
        resource_cost = PrivateOfferResourceCost.from_raw(data.get("costEmpireResources"))
        auto_accept = js_truthy(data.get("autoAccept"))

        rewards: list[Collectable] = []
        rewards_overload = False
        if isinstance(reward_components := data.get("rewardComponents"), list):
            for component in reward_components:
                comp = _dict(component)
                if comp.get("name") == "standardReward":
                    params = _dict(comp.get("params"))
                    if params.get("OL") == 1:
                        rewards_overload = True
                    # Exclude metadata keys that Collectable.from_object would treat as OTHER
                    clean_params = {k: v for k, v in params.items() if k != "OL"}
                    rewards.extend(Collectable.from_object(clean_params))

        interface_button: PrivateOfferVisualButton | None = None
        offer_dialog: PrivateOfferDialog | None = None
        quest_dialog: PrivateOfferDialog | None = None
        quest_accept_dialog: PrivateOfferDialog | None = None
        finish_dialog: PrivateOfferDialog | None = None
        failed_dialog: PrivateOfferDialog | None = None
        hide_event_ids: tuple[int, ...] = ()
        euro_amount: float | None = None
        sub_offer_discount: int | None = None
        sub_offer_old_cost: int | None = None

        if isinstance(visual_components := data.get("visualComponents"), list):
            for component in visual_components:
                comp = _dict(component)
                name = comp.get("name")
                raw_params = comp.get("params")
                if name == "interfaceButton":
                    interface_button = PrivateOfferVisualButton.from_params(raw_params)
                elif name == "offerDialog":
                    offer_dialog = PrivateOfferDialog.from_params("offerDialog", raw_params)
                elif name == "questDialog":
                    quest_dialog = PrivateOfferDialog.from_params("questDialog", raw_params)
                elif name == "questAcceptDialog":
                    quest_accept_dialog = PrivateOfferDialog.from_params("questAcceptDialog", raw_params)
                elif name == "finishDialog":
                    finish_dialog = PrivateOfferDialog.from_params("finishDialog", raw_params)
                elif name == "failedDialog":
                    failed_dialog = PrivateOfferDialog.from_params("failedDialog", raw_params)
                elif name == "hideEvents":
                    hide_event_ids = _int_tuple(_dict(raw_params).get("EIDS"))
                elif name == "euroAmount":
                    amounts = _dict(raw_params).get("A")
                    if isinstance(amounts, list) and amounts:
                        euro_amount = js_number_or_none(amounts[0])
                elif name == "subOffer":
                    sub = _dict(raw_params)
                    if sub.get("DC") is not None:
                        sub_offer_discount = js_int(sub.get("DC"))
                    if sub.get("OC") is not None:
                        sub_offer_old_cost = js_int(sub.get("OC"))

        additional_costs: list[Collectable] = []
        package_ids: tuple[int, ...] = ()
        prime_sale_wod_ids: tuple[int, ...] = ()
        prime_sale_discount: int | None = None
        is_timeless = False
        timeless_total_seconds = 0
        is_one_time_offer = False

        if isinstance(additional_components := data.get("additionalComponents"), list):
            for component in additional_components:
                comp = _dict(component)
                name = comp.get("name")
                params = _dict(comp.get("params"))
                if name == "packageIDs":
                    package_ids = _int_tuple(params.get("IDS"))
                elif name in ("primeSale", "primeSaleUpgrades", "primeSaleSkipBuilding"):
                    prime_sale_wod_ids = _int_tuple(params.get("wodID"))
                    if params.get("discount") is not None:
                        prime_sale_discount = js_int(params.get("discount"))
                elif name == "isTimeless":
                    is_timeless = js_truthy(params.get("TML"))
                    if params.get("TS") is not None:
                        timeless_total_seconds = js_int(params.get("TS"))
                elif name == "isOneTimeOffer":
                    is_one_time_offer = js_truthy(params.get("OTO"))
                elif name == "cost" and params.get("CID") is not None:
                    cid = js_string(params.get("CID"))
                    amt = js_int(params.get("AMT"))
                    if cid:
                        additional_costs.extend(Collectable.from_object({cid: [amt]}))

        return cls(
            index=index,
            coins_cost=coins_cost,
            rubies_cost=rubies_cost,
            resource_cost=resource_cost,
            additional_costs=tuple(additional_costs),
            euro_amount=euro_amount,
            auto_accept=auto_accept,
            rewards=tuple(rewards),
            rewards_overload=rewards_overload,
            interface_button=interface_button,
            offer_dialog=offer_dialog,
            quest_dialog=quest_dialog,
            quest_accept_dialog=quest_accept_dialog,
            finish_dialog=finish_dialog,
            failed_dialog=failed_dialog,
            hide_event_ids=hide_event_ids,
            sub_offer_discount=sub_offer_discount,
            sub_offer_old_cost=sub_offer_old_cost,
            package_ids=package_ids,
            prime_sale_wod_ids=prime_sale_wod_ids,
            prime_sale_discount=prime_sale_discount,
            is_timeless=is_timeless,
            timeless_total_seconds=timeless_total_seconds,
            is_one_time_offer=is_one_time_offer,
        )


def _parse_quest_progress(entries: Any, existing: Mapping[str, Any] | None = None) -> dict[str, Any]:
    progress = dict(existing) if existing else {}
    if isinstance(entries, list):
        for item in entries:
            entry = _dict(item)
            name = entry.get("name")
            if isinstance(name, str) and name:
                progress[name] = entry.get("params")
    return progress


class PrivateOffer(EmpireModel):
    """
    A live private offer pushed in ``core_pol`` (``PrivateOfferVO``).

    Client: ``BasicPrivateOfferData.parse_POL`` and ``PrivateOfferVO.loadFromParamObject`` (Game.bundle)
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    offer_id: int
    state: EnumOrInt[PrivateOfferState]
    end_time: float = math.inf
    has_infinite_time: bool = True
    duration_seconds: int | None = None
    updated_at: float = 0.0
    options: tuple[PrivateOfferOption, ...] = ()
    quest_conditions: dict[str, Any] = Field(default_factory=dict)
    quest_progress: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)

    @property
    def primary_option(self) -> PrivateOfferOption | None:
        return self.options[0] if self.options else None

    @property
    def interface_button(self) -> PrivateOfferVisualButton | None:
        return self.primary_option.interface_button if self.primary_option else None

    @property
    def rewards(self) -> tuple[Collectable, ...]:
        return self.primary_option.rewards if self.primary_option else ()

    @property
    def rubies_cost(self) -> int | None:
        return self.primary_option.rubies_cost if self.primary_option else None

    @property
    def coins_cost(self) -> int | None:
        return self.primary_option.coins_cost if self.primary_option else None

    @property
    def resource_cost(self) -> PrivateOfferResourceCost | None:
        return self.primary_option.resource_cost if self.primary_option else None

    @property
    def active_dialog(self) -> PrivateOfferDialog | None:
        """The dialog component selected for the offer's current state (``CastlePrivateOfferDialogCreator``)."""
        option = self.primary_option
        if option is None:
            return None
        state = self.state
        if isinstance(state, PrivateOfferState):
            if state.is_failed and option.failed_dialog is not None:
                return option.failed_dialog
            if state is PrivateOfferState.QUEST_PENDING and option.quest_accept_dialog is not None:
                return option.quest_accept_dialog
            if state is PrivateOfferState.QUEST_STARTED and option.quest_dialog is not None:
                return option.quest_dialog
            if state in (PrivateOfferState.OFFER_READY, PrivateOfferState.OFFER_PENDING):
                return option.offer_dialog or option.quest_dialog
            if state in (PrivateOfferState.OFFER_SUCCEEDED, PrivateOfferState.ITERATION_SUCCEEDED):
                return option.finish_dialog
        return option.offer_dialog or option.quest_dialog

    @property
    def dialog_name(self) -> str | None:
        dialog = self.active_dialog
        return dialog.dialog_name if dialog and dialog.dialog_name else None

    @property
    def is_finished(self) -> bool:
        return not isinstance(self.state, PrivateOfferState) or self.state.is_finished

    @property
    def is_in_offers_overview(self) -> bool:
        """Whether this offer appears as an icon in the Offers Overview bar."""
        option = self.primary_option
        if option is None or option.interface_button is None:
            return False
        if option.is_one_time_offer or self.dialog_name == BESTSELLER_DIALOG_NAME:
            return False
        if option.interface_button.panel_type != OFFERS_OVERVIEW_PANEL_TYPE:
            return False
        return isinstance(self.state, PrivateOfferState) and self.state.is_visible_in_ui

    @property
    def is_purchasable_with_oop(self) -> bool:
        """Whether this offer has an in-game currency or free ``oop`` purchase path."""
        option = self.primary_option
        if option is None or not isinstance(self.state, PrivateOfferState) or not self.state.is_visible_in_ui:
            return False
        return (
            option.rubies_cost is not None
            or option.coins_cost is not None
            or option.resource_cost is not None
            or bool(option.additional_costs)
        )

    def remaining_seconds(self, now: float | None = None) -> float:
        """Seconds until the offer expires; ``inf`` when timeless/infinite, 0 once expired."""
        if self.has_infinite_time:
            return math.inf
        return max(0.0, self.end_time - _now(now))

    def is_active(self, now: float | None = None) -> bool:
        """Whether the offer is not finished and has not expired."""
        if self.is_finished:
            return False
        return self.has_infinite_time or self.end_time > _now(now)

    @classmethod
    def from_entry(cls, entry: Mapping[str, Any], now: float, wall_now: float | None = None) -> PrivateOffer:
        """Build a new private offer from a ``core_pol`` entry (``PrivateOfferVO.loadFromParamObject``)."""
        oid = js_int(entry.get("OID"))
        state = js_int(entry.get("OS"))
        rs = js_number_or_none(entry.get("RS")) if js_truthy(entry.get("RS")) else None
        if rs is not None:
            end_time = now + rs
            has_infinite = False
        else:
            end_time = math.inf
            has_infinite = True
        duration = js_parse_int(entry.get("D")) if entry.get("D") is not None else None
        options = tuple(
            PrivateOfferOption.from_raw(idx, item)
            for idx, item in enumerate(entry.get("OD") or ())
            if isinstance(item, dict)
        )
        qd = _dict(entry.get("QD"))
        progress = _parse_quest_progress(entry.get("PC"))
        return cls(
            offer_id=oid,
            state=state,
            end_time=end_time,
            has_infinite_time=has_infinite,
            duration_seconds=duration,
            updated_at=time.time() if wall_now is None else wall_now,
            options=options,
            quest_conditions=dict(qd),
            quest_progress=progress,
            raw=dict(entry),
        )

    def with_update(self, entry: Mapping[str, Any], now: float, wall_now: float | None = None) -> PrivateOffer:
        """Apply a later ``core_pol`` entry over an existing offer (``BasicPrivateOfferData.parse_POL``)."""
        if self.state == PrivateOfferState.PRECONDITION:
            return PrivateOffer.from_entry(entry, now, wall_now)
        state = js_int(entry.get("OS"))
        rs = js_parse_int(entry.get("RS")) if entry.get("RS") is not None else -1
        if rs is not None and rs != -1:
            end_time = now + rs
            has_infinite = False
        else:
            end_time = math.inf
            has_infinite = True
        progress = _parse_quest_progress(entry.get("PC"), self.quest_progress)
        merged_raw = {**self.raw, **entry}
        # Re-read options if the update carries a new OD payload
        options = (
            tuple(
                PrivateOfferOption.from_raw(idx, item) for idx, item in enumerate(entry["OD"]) if isinstance(item, dict)
            )
            if isinstance(entry.get("OD"), list) and entry["OD"]
            else self.options
        )
        return self.model_copy(
            update={
                "state": PrivateOfferState(state) if state in PrivateOfferState._value2member_map_ else state,
                "end_time": end_time,
                "has_infinite_time": has_infinite,
                "updated_at": time.time() if wall_now is None else wall_now,
                "options": options,
                "quest_progress": progress,
                "raw": merged_raw,
            }
        )

    def with_duration(self, remaining_seconds: int | None, now: float, wall_now: float | None = None) -> PrivateOffer:
        """Apply an ``odc`` remaining-duration reply (``BasicPrivateOfferData.parse_ODC``)."""
        if remaining_seconds is not None and remaining_seconds != -1:
            end_time = now + remaining_seconds
            has_infinite = False
        else:
            end_time = math.inf
            has_infinite = True
        return self.model_copy(
            update={
                "end_time": end_time,
                "has_infinite_time": has_infinite,
                "updated_at": time.time() if wall_now is None else wall_now,
            }
        )


class GlobalOffer(EmpireModel):
    """
    A Prime Time or dynamic discount offer pushed in ``core_poe`` or ``dio``.

    Client: ``CastleGlobalOfferData`` and ``GlobalOfferVO`` (Game.bundle)
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    offer_type: EnumOrInt[GlobalOfferType]
    scope: GlobalOfferScope
    end_time: float
    start_time: float | None = None
    is_timeless: bool = False
    bonus_standard: int = 0
    bonus_premium: int = 0
    type_id: int = 0
    updated_at: float = 0.0

    def remaining_seconds(self, now: float | None = None) -> float:
        return max(0.0, self.end_time - _now(now))

    def is_active(self, now: float | None = None) -> bool:
        return self.is_timeless or self.end_time > _now(now)


class PayPrivateOfferRequest(BaseRequest):
    """
    Purchase or accept a private offer option.

    Command: oop
    Payload: {"OID": offer_id, "C": 1, "ODI": [option_index, ...]}

    Client: ``C2SOfferOfferPayVO`` and ``BasicPrivateOfferData.sendOfferPay`` (Game.bundle)
    """

    command = "oop"

    offer_id: int = Field(validation_alias="OID", description="The private offer id")
    choice_flag: int = Field(validation_alias="C", default=1, description="Always 1, as set by C2SOfferOfferPayVO")
    option_indices: list[int] = Field(
        validation_alias="ODI",
        default_factory=lambda: [0],
        description="Offer description indices to buy (e.g. [0] or [0, 1, 2])",
    )


class PayPrivateOfferResponse(BaseResponse):
    """Reply to ``oop``; the server confirms with ALL_OK and follows with a ``core_pol`` state update."""

    command = "oop"


class CheckPrivateOfferDurationRequest(BaseRequest):
    """
    Check the remaining duration of a private offer.

    Command: odc
    Payload: {"OID": offer_id}

    Client: ``C2SOfferDurationCheckVO`` (Game.bundle)
    """

    command = "odc"

    offer_id: int = Field(validation_alias="OID", description="The private offer id")


class CheckPrivateOfferDurationResponse(BaseResponse):
    """
    Remaining duration of a private offer.

    Command: odc
    Payload: {"OID": offer_id, "RS": remaining_seconds}

    Client: ``ODCCommand`` and ``BasicPrivateOfferData.parse_ODC`` (Game.bundle)
    """

    command = "odc"

    offer_id: int = Field(validation_alias="OID", description="The private offer id")
    remaining_seconds: int | None = Field(
        validation_alias="RS", default=None, description="Remaining seconds, or None / -1 for infinite"
    )


class PrivateOfferEntry(EmpireModel):
    """One element of a ``core_pol`` array, validated before state merges it into a :class:`PrivateOffer`."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="allow")

    offer_id: int = Field(validation_alias="OID", description="The private offer id")
    has_sms: bool = Field(default=False, description="Whether the entry carries an SMS block")
    raw: dict[str, Any] = Field(default_factory=dict, description="Original entry dict")

    @classmethod
    def from_raw(cls, entry: Any) -> PrivateOfferEntry | None:
        if not isinstance(entry, dict) or entry.get("OID") is None:
            return None
        return cls(
            OID=js_int(entry.get("OID")),
            has_sms=bool(entry.get("SMS")),
            raw=dict(entry),
        )


class PrimeOfferEventResponse(BaseResponse):
    """
    Global or private Prime Time / in-game discount push.

    Command: core_poe
    Client: ``POECommand`` and ``CastleGlobalOfferData.parse_POE`` (Game.bundle)
    """

    command = "core_poe"

    event_type: ClientInt = Field(validation_alias="type", description="0 = PPT, 1 = SOE, 2 = SIO")
    remaining_time: ClientInt = Field(validation_alias="remainingTime", default=0)
    duration: ClientInt = Field(validation_alias="duration", default=0)
    bonus_standard: ClientInt = Field(validation_alias="bonusStandard", default=0)
    bonus_premium: ClientInt = Field(validation_alias="bonusPremium", default=0)
    type_id: ClientInt = Field(validation_alias="typeId", default=0)
    is_timeless_raw: int | str | bool | None = Field(validation_alias="isTimeless", default=None)

    def to_global_offer(self, now: float, wall_now: float) -> GlobalOffer | None:
        if self.event_type == 1:
            if self.remaining_time <= 0:
                return None
            dur = self.duration if self.duration else self.remaining_time
            return GlobalOffer(
                offer_type=GlobalOfferType.GLOBAL_PRIME_TIME,
                scope=GlobalOfferScope.GLOBAL,
                end_time=now + self.remaining_time,
                start_time=now - max(0, dur - self.remaining_time),
                is_timeless=self.is_timeless_raw == 1,
                bonus_standard=self.bonus_standard,
                bonus_premium=self.bonus_premium,
                updated_at=wall_now,
            )
        if self.event_type == 0:
            if self.remaining_time <= 0:
                return None
            end_time = now + self.remaining_time
            return GlobalOffer(
                offer_type=GlobalOfferType.PRIVATE_PRIME_TIME,
                scope=GlobalOfferScope.PRIVATE,
                end_time=end_time,
                start_time=end_time - self.duration if self.duration > 0 else None,
                is_timeless=str(self.is_timeless_raw).lower() == "true",
                bonus_standard=self.bonus_standard,
                bonus_premium=self.bonus_premium,
                type_id=self.type_id,
                updated_at=wall_now,
            )
        if self.event_type == 2:
            if self.remaining_time <= 0:
                return None
            return GlobalOffer(
                offer_type=GlobalOfferType.SPECIAL_INGAME_OFFER,
                scope=GlobalOfferScope.GLOBAL,
                end_time=now + self.remaining_time,
                bonus_premium=self.bonus_premium,
                updated_at=wall_now,
            )
        return None


class DynamicOfferEventResponse(BaseResponse):
    """
    Dynamic private offer push (e.g. skip discount).

    Command: dio
    Client: ``DIOCommand`` and ``CastleGlobalOfferData.parse_DIO`` (Game.bundle)
    """

    command = "dio"

    offer_type: ClientInt = Field(validation_alias="T")
    remaining_time: ClientInt = Field(validation_alias="RT", default=0)
    discount_percent: ClientInt = Field(validation_alias="DP", default=0)

    def to_global_offer(self, now: float, wall_now: float) -> GlobalOffer | None:
        if self.remaining_time <= 0:
            return None
        return GlobalOffer(
            offer_type=self.offer_type,
            scope=GlobalOfferScope.PRIVATE,
            end_time=now + self.remaining_time,
            bonus_premium=self.discount_percent,
            updated_at=wall_now,
        )


__all__ = [
    "BESTSELLER_DIALOG_NAME",
    "CORE_OK_STATUS",
    "OFFERS_OVERVIEW_PANEL_TYPE",
    "CheckPrivateOfferDurationRequest",
    "CheckPrivateOfferDurationResponse",
    "DynamicOfferEventResponse",
    "GlobalOffer",
    "GlobalOfferScope",
    "GlobalOfferType",
    "PayPrivateOfferRequest",
    "PayPrivateOfferResponse",
    "PrimeOfferEventResponse",
    "PrivateOffer",
    "PrivateOfferDialog",
    "PrivateOfferEntry",
    "PrivateOfferOption",
    "PrivateOfferResourceCost",
    "PrivateOfferState",
    "PrivateOfferVisualButton",
]
