"""Private offers (``core_pol``, ``odc``) and global/prime-time offers (``core_poe``, ``dio``) in GameState."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from empire_core.shop.offers import (
    CORE_OK_STATUS,
    CheckPrivateOfferDurationResponse,
    DynamicOfferEventResponse,
    GlobalOffer,
    GlobalOfferScope,
    GlobalOfferType,
    PrimeOfferEventResponse,
    PrivateOffer,
    PrivateOfferEntry,
)
from empire_core.state.base import StateBase, read_section
from empire_core.utils import callbacks

logger = logging.getLogger(__name__)
_clock = time.monotonic

PrivateOfferCallback = Callable[[PrivateOffer], Any]
PrivateOffersCallback = Callable[[dict[int, PrivateOffer]], Any]
GlobalOffersCallback = Callable[[tuple[GlobalOffer, ...]], Any]

_POE_TYPE_SOE = 1


class OfferState(StateBase):
    """Private and global offer state kept current from ``core_pol``, ``odc``, ``core_poe`` and ``dio``."""

    on_private_offer_added = callbacks.Event[PrivateOffer]()
    """Fires when a new active private offer arrives in ``core_pol``."""

    on_private_offer_updated = callbacks.Event[PrivateOffer]()
    """Fires when an active private offer is updated in ``core_pol`` or ``odc``."""

    on_private_offer_removed = callbacks.Event[PrivateOffer]()
    """Fires when a private offer transitions to a finished state and is removed."""

    on_private_offers_updated = callbacks.Event[dict[int, PrivateOffer]]()
    """Fires after any ``core_pol`` or ``odc`` update with a copy of active private offers."""

    on_global_offers_updated = callbacks.Event[tuple[GlobalOffer, ...]]()
    """Fires after any ``core_poe`` or ``dio`` update with the active global/prime-time offers."""

    def _handle_core_pol(self, data: Any, error_code: int = 0) -> bool:
        """Handle a ``core_pol`` private offer list push.

        Client: ``POLCommand.exec`` accepts ``ALL_OK`` (0) and ``CoreErrorIdConstants.OK`` (10005),
        then passes the parsed JSON array to ``BasicPrivateOfferData.parse_POL``.
        """
        if error_code not in (0, CORE_OK_STATUS) or not isinstance(data, list):
            return False
        now = _clock()
        wall_now = time.time()
        offers = dict(self.private_offers)
        added: list[PrivateOffer] = []
        updated: list[PrivateOffer] = []
        removed: list[PrivateOffer] = []
        for raw in data:
            entry = PrivateOfferEntry.from_raw(raw)
            if entry is None:
                continue
            # Client: BasicPrivateOfferData.isPrimeDayPrivateOfferSmsAndInvalid skips offer 1805 without SMS
            if entry.offer_id == 1805 and not entry.has_sms:
                continue
            existing = offers.get(entry.offer_id)
            if existing is not None:
                offer = existing.with_update(entry.raw, now, wall_now)
                if offer.is_finished:
                    offers.pop(entry.offer_id, None)
                    removed.append(offer)
                else:
                    offers[entry.offer_id] = offer
                    updated.append(offer)
            else:
                offer = PrivateOffer.from_entry(entry.raw, now, wall_now)
                if offer.is_finished:
                    removed.append(offer)
                else:
                    offers[entry.offer_id] = offer
                    added.append(offer)
        self.private_offers = offers
        self._private_offers_updated_at = wall_now
        for offer in added:
            self._fire(self.on_private_offer_added, offer)
        for offer in updated:
            self._fire(self.on_private_offer_updated, offer)
        for offer in removed:
            self._fire(self.on_private_offer_removed, offer)
        self._fire(self.on_private_offers_updated, dict(self.private_offers))
        return True

    def _handle_odc(self, data: Any) -> None:
        """Handle an ``odc`` private offer duration reply (``BasicPrivateOfferData.parse_ODC``)."""
        reply = read_section(CheckPrivateOfferDurationResponse, data, "a private offer duration")
        if reply is None:
            return
        existing = self.private_offers.get(reply.offer_id)
        if existing is None:
            return
        wall_now = time.time()
        updated = existing.with_duration(reply.remaining_seconds, _clock(), wall_now)
        self.private_offers = {**self.private_offers, reply.offer_id: updated}
        self._private_offers_updated_at = wall_now
        self._fire(self.on_private_offer_updated, updated)
        self._fire(self.on_private_offers_updated, dict(self.private_offers))

    def _handle_core_poe(self, data: Any) -> None:
        """Handle a ``core_poe`` global/prime-time offer push (``CastleGlobalOfferData.parse_POE``)."""
        reply = read_section(PrimeOfferEventResponse, data, "a prime offer event")
        if reply is None:
            return
        now = _clock()
        wall_now = time.time()
        current = [offer for offer in self.global_offers if offer.is_active(now)]
        new_offer = reply.to_global_offer(now, wall_now)
        if reply.event_type == _POE_TYPE_SOE:
            current = [
                existing
                for existing in current
                if not (
                    existing.scope is GlobalOfferScope.GLOBAL
                    and existing.offer_type == GlobalOfferType.GLOBAL_PRIME_TIME
                )
            ]
            if new_offer is not None:
                current.append(new_offer)
        elif new_offer is not None:
            current.append(new_offer)
        else:
            return
        current.sort(key=lambda item: item.end_time)
        self.global_offers = tuple(current)
        self._global_offers_updated_at = wall_now
        self._fire(self.on_global_offers_updated, self.global_offers)

    def _handle_dio(self, data: Any) -> None:
        """Handle a ``dio`` dynamic offer push (``CastleGlobalOfferData.parse_DIO``)."""
        reply = read_section(DynamicOfferEventResponse, data, "a dynamic offer")
        if reply is None:
            return
        now = _clock()
        wall_now = time.time()
        new_offer = reply.to_global_offer(now, wall_now)
        if new_offer is None:
            return
        current = [offer for offer in self.global_offers if offer.is_active(now)]
        current.append(new_offer)
        current.sort(key=lambda item: item.end_time)
        self.global_offers = tuple(current)
        self._global_offers_updated_at = wall_now
        self._fire(self.on_global_offers_updated, self.global_offers)

    def _expire_global_offers(self) -> None:
        if not self.global_offers:
            return
        now = _clock()
        alive = tuple(offer for offer in self.global_offers if offer.is_active(now))
        if len(alive) != len(self.global_offers):
            self.global_offers = alive
            self._fire(self.on_global_offers_updated, alive)

    def get_private_offers(self) -> dict[int, PrivateOffer]:
        """Active private offers by offer id, in insertion order; a copy."""
        with self._lock:
            return dict(self.private_offers)

    def get_private_offer(self, offer_id: int) -> PrivateOffer | None:
        """One active private offer by offer id, or None when absent."""
        with self._lock:
            return self.private_offers.get(offer_id)

    def get_private_offers_last_updated(self) -> float | None:
        """Wall-clock timestamp when private offers were last updated; None until a ``core_pol`` arrived."""
        with self._lock:
            return self._private_offers_updated_at

    def get_global_offers(self) -> tuple[GlobalOffer, ...]:
        """Active global/prime-time offers sorted by expiry."""
        with self._lock:
            self._expire_global_offers()
            return self.global_offers

    def get_global_offers_last_updated(self) -> float | None:
        """Wall-clock timestamp when global offers were last updated; None until a ``core_poe`` or ``dio`` arrived."""
        with self._lock:
            return self._global_offers_updated_at

    def get_hidden_event_ids(self) -> frozenset[int]:
        """Event ids hidden by active private offers' ``hideEvents`` visual components."""
        with self._lock:
            return frozenset(
                event_id
                for offer in self.private_offers.values()
                for option in offer.options
                for event_id in option.hide_event_ids
            )
