"""Event and slum shops: buying a package at its fixed price, and how often you bought each."""

from __future__ import annotations

from collections.abc import Iterable

from empire_core.enums import CollectableKind, GGEError, Kingdom, PackageBuyType
from empire_core.events.models import PackageShopEvent
from empire_core.exceptions import CommandError, EventNotRunningError, NotEnoughSpecialCurrencyError
from empire_core.gamedata import PackageDef, PackageId
from empire_core.gamedata.ids.events import Event
from empire_core.services.base import BaseService
from empire_core.shop.models import (
    BuyEventPackageRequest,
    BuyEventPackageResponse,
    GetPackageBuyCountsRequest,
    PackageBuyCountsResponse,
)
from empire_core.shop.offers import (
    CheckPrivateOfferDurationRequest,
    CheckPrivateOfferDurationResponse,
    GlobalOffer,
    PayPrivateOfferRequest,
    PayPrivateOfferResponse,
    PrivateOffer,
)


class ShopService(BaseService):
    """
    The packages events' and slums' shops sell for a fixed price in coins, rubies, goods or event currencies.

    Reached as client.shop.
    """

    @property
    def package_buy_counts(self) -> dict[PackageId, int] | None:
        """How often you bought each package, by package id, from the last ``gbc`` and the purchases since; None
        until one came."""
        return self.client.state.get_package_buy_counts()

    def bought_count(self, package: PackageDef) -> int:
        """
        How often you bought a package with a stock, as last read; 0 for a package without one, whose count the
        client does not keep.

        Client: ``CastleEventPackageData.parseBoughtCount`` (split.js line 670404) keeps a count only for a
        package that ``isStockLimited``
        """
        if not package.is_stock_limited:
            return 0
        return (self.package_buy_counts or {}).get(package.package_id, 0)

    def get_package_buy_counts(self, castle_id: int, *, timeout: float = 5.0) -> dict[PackageId, int]:
        """
        Ask how often you bought each package with a stock, as a shop opened in one of your castles does.

        Raises:
            UnknownCastleError: The castle is not one of yours
            CommandError: The server refused the request

        Client: ``AModernPackageShopDialogSublayer.show`` (split.js line 149614) and
        ``BuyEventPackagesComponent.requestPackageBuyCountUpdate`` (split.js line 214359)
        """
        castle = self._require_own_castle(castle_id)
        request = GetPackageBuyCountsRequest(castle_id=castle.id, kingdom=castle.kingdom_id)
        reply = self.request(request, PackageBuyCountsResponse, timeout=timeout)
        return {count.package_id: count.bought_count for count in reply.counts or ()}

    def buy_event_package(
        self,
        event: PackageShopEvent | Event,
        package: PackageDef | PackageId,
        castle_id: int,
        amount: int = 1,
        *,
        spend_rubies: bool = False,
        timeout: float = 5.0,
    ) -> BuyEventPackageResponse:
        """
        Buy a package in a running event's shop at its price, in the kingdom of one of your castles.

        A building goes to that castle. A price in rubies needs ``spend_rubies``, which also lets the server take
        rubies for the costs you lack, as the client's resource dialog offers. A package priced by your storages
        is refused; so is more than its stock leaves, or more than one of a package the client sells one at a
        time (:meth:`PackageDef.may_be_bought_in_bulk`).

        Raises:
            EventNotRunningError: The event is not running
            ValueError: The event sells no packages or not this one, ``amount`` is below 1, above what is left or
                above 1 for a package sold one at a time, the package is priced by your storages, or it costs
                rubies and ``spend_rubies`` is False
            UnknownCastleError: The castle is not one of yours
            GameDataNotLoadedError: The game data cannot be loaded
            NotEnoughSpecialCurrencyError: You lack the event currency it costs
            CommandError: The server refused

        Client: ``AMerchantBuyDialog.onBtnOkClick``, ``getBuyType`` and ``getBuyTypeId`` (split.js lines
        214956-215018); ``ModernPackageShopBuyElementBottomMenu.onOfferAccepted`` (split.js line 367863) sends the
        amount chosen; ``CastleGenericSliderBuyDialog`` (split.js line 34317) offers more than one only where
        ``mayBeBoughtInBulk``
        """
        event_id = event.event_id if isinstance(event, PackageShopEvent) else event
        running = self.client.state.get_event(event_id)
        if running is None:
            raise EventNotRunningError(int(event_id))
        if not isinstance(running, PackageShopEvent):
            raise ValueError(f"event {running.event_id} sells no packages")
        package_id = package.package_id if isinstance(package, PackageDef) else package
        sold = next(
            (p for p in running.packages(game_data=self._require_game_data()) if p.package_id == package_id), None
        )
        if sold is None:
            raise ValueError(f"event {running.event_id} does not sell package {package_id}")
        return self._buy_package(
            sold,
            PackageBuyType.EVENT,
            int(running.event_id),
            castle_id,
            amount,
            spend_rubies=spend_rubies,
            timeout=timeout,
        )

    def slum_packages(self, kingdom: Kingdom) -> tuple[PackageDef, ...]:
        """
        The packages a kingdom's slum sells you, those of the levels reached. The Storm Islands' slum is Luna's trade
        boat, which sells for aquamarine and has no levels to reach.

        A package may still be refused for your level (``PackageDef.min_level`` and the limits beside it).

        Raises:
            GameDataNotLoadedError: The game data cannot be loaded

        Client: ``CastleSlumPackageDialog.getItemListVOs``, and ``CastleAquamarineShopDialog.getItemListVOs`` for the
        Storm Islands
        """
        data = self._require_game_data()
        kingdoms = self.client.state.get_kingdoms()
        unlock = kingdoms.kingdom(kingdom) if kingdoms is not None else None
        reached = unlock.slum_level if unlock is not None else 0
        return tuple(
            data.packages[package_id]
            for row in data.slums
            if row.kingdom_id == kingdom and (kingdom == Kingdom.STORM or row.level <= reached)
            for package_id in row.package_ids
            if package_id in data.packages
        )

    def buy_slum_package(
        self,
        package: PackageDef | PackageId,
        castle_id: int,
        amount: int = 1,
        *,
        spend_rubies: bool = False,
        timeout: float = 5.0,
    ) -> BuyEventPackageResponse:
        """
        Buy a package from the slum of the kingdom one of your castles is in, such as Luna's trade boat on the Storm
        Islands, which sells for aquamarine.

        The checks and ``spend_rubies`` are those of :meth:`buy_event_package`.

        Raises:
            ValueError: The slum does not sell the package, or :meth:`buy_event_package` would refuse it
            UnknownCastleError: The castle is not one of yours
            GameDataNotLoadedError: The game data cannot be loaded
            CommandError: The server refused

        Client: ``AMerchantBuyDialog.getBuyType`` and ``getBuyTypeId``, opened without an event
        """
        kingdom = self._require_own_castle(castle_id).kingdom_id
        package_id = package.package_id if isinstance(package, PackageDef) else package
        sold = next((p for p in self.slum_packages(kingdom) if p.package_id == package_id), None)
        if sold is None:
            raise ValueError(f"the slum of kingdom {kingdom} does not sell package {package_id}")
        return self._buy_package(
            sold, PackageBuyType.SLUM, -1, castle_id, amount, spend_rubies=spend_rubies, timeout=timeout
        )

    def _buy_package(
        self,
        sold: PackageDef,
        buy_type: PackageBuyType,
        buy_type_id: int,
        castle_id: int,
        amount: int,
        *,
        spend_rubies: bool,
        timeout: float,
    ) -> BuyEventPackageResponse:
        package_id = sold.package_id
        if sold.has_custom_price:
            raise ValueError(f"package {package_id} is priced by your storages, which is not supported")
        bought = self.bought_count(sold)
        left = sold.remaining_stock(bought)
        if not 1 <= amount <= left:
            raise ValueError(f"package {package_id}: {amount} asked, {left} left to buy")
        if amount > 1 and not sold.may_be_bought_in_bulk(bought):
            raise ValueError(f"package {package_id} is bought one at a time")
        rubies = sum(cost.amount for cost in sold.costs if cost.kind is CollectableKind.RUBIES) * amount
        self._require_spend_rubies(spend_rubies, f"package {package_id} costs {rubies} rubies" if rubies > 0 else None)
        castle = self._require_own_castle(castle_id)
        request = BuyEventPackageRequest(
            package_id=package_id,
            buy_type=buy_type,
            buy_type_id=buy_type_id,
            amount=amount,
            kingdom=castle.kingdom_id,
            castle_id=castle.id if sold.places_building else -1,
            pay_with_rubies=spend_rubies,
        )
        try:
            return self.request(request, BuyEventPackageResponse, timeout=timeout, spend_rubies=spend_rubies)
        except CommandError as e:
            if e.error is GGEError.NOT_ENOUGH_SPECIAL_CURRENCY:
                raise NotEnoughSpecialCurrencyError(e.command, e.code, e.payload) from e
            raise

    @property
    def private_offers(self) -> dict[int, PrivateOffer]:
        """Active private offers pushed by ``core_pol``, keyed by offer id."""
        return self.client.state.get_private_offers()

    @property
    def global_offers(self) -> tuple[GlobalOffer, ...]:
        """Active global/prime-time offers pushed by ``core_poe`` and ``dio``."""
        return self.client.state.get_global_offers()

    def check_private_offer_duration(self, offer_id: int, *, timeout: float = 5.0) -> CheckPrivateOfferDurationResponse:
        """Ask the server for the remaining duration of a private offer (``odc``)."""
        return self.request(
            CheckPrivateOfferDurationRequest(offer_id=offer_id),
            CheckPrivateOfferDurationResponse,
            timeout=timeout,
        )

    def pay_private_offer(
        self,
        offer_id: int,
        option_index: int | Iterable[int] = 0,
        *,
        spend_rubies: bool = False,
        timeout: float = 5.0,
    ) -> PayPrivateOfferResponse:
        """
        Purchase or accept a private offer option (``oop``).

        Requires ``spend_rubies=True`` when any selected option has a positive ruby cost.

        Client: ``BasicPrivateOfferData.sendOfferPay`` / ``sendOfferPayAll`` (Game.bundle)
        """
        offer = self.client.state.get_private_offer(offer_id)
        if offer is None or offer.is_finished:
            raise ValueError(f"private offer {offer_id} is not active")
        indices = [option_index] if isinstance(option_index, int) else list(option_index)
        if not indices:
            raise ValueError("at least one option index is required")
        if any(idx < 0 or idx >= len(offer.options) for idx in indices):
            raise ValueError(f"private offer {offer_id}: invalid option indices {indices}")
        rubies = sum(offer.options[idx].rubies_cost or 0 for idx in indices)
        self._require_spend_rubies(
            spend_rubies,
            f"private offer {offer_id} costs {rubies} rubies" if rubies > 0 else None,
        )
        request = PayPrivateOfferRequest(offer_id=offer_id, option_indices=indices)
        return self.request(request, PayPrivateOfferResponse, timeout=timeout, spend_rubies=spend_rubies)
