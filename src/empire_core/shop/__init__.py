"""Event shops: buying event packages at their fixed price, and how often you bought each."""

from typing import TYPE_CHECKING

from empire_core.enums import Kingdom, PackageBuyType
from empire_core.utils.lazy import lazy_exports

from .models import (
    UNSUPPORTED_BUY_TYPES,
    BuyEventPackageRequest,
    BuyEventPackageResponse,
    GetPackageBuyCountsRequest,
    PackageBuyCount,
    PackageBuyCountsResponse,
)
from .offers import (
    BESTSELLER_DIALOG_NAME,
    CORE_OK_STATUS,
    OFFERS_OVERVIEW_PANEL_TYPE,
    CheckPrivateOfferDurationRequest,
    CheckPrivateOfferDurationResponse,
    GlobalOffer,
    GlobalOfferScope,
    GlobalOfferType,
    PayPrivateOfferRequest,
    PayPrivateOfferResponse,
    PrivateOffer,
    PrivateOfferDialog,
    PrivateOfferOption,
    PrivateOfferResourceCost,
    PrivateOfferState,
    PrivateOfferVisualButton,
)
from .service import ShopService

if TYPE_CHECKING:
    from empire_core.gamedata import Event

__all__ = [
    "BESTSELLER_DIALOG_NAME",
    "CORE_OK_STATUS",
    "OFFERS_OVERVIEW_PANEL_TYPE",
    "UNSUPPORTED_BUY_TYPES",
    "BuyEventPackageRequest",
    "BuyEventPackageResponse",
    "CheckPrivateOfferDurationRequest",
    "CheckPrivateOfferDurationResponse",
    "GetPackageBuyCountsRequest",
    "GlobalOffer",
    "GlobalOfferScope",
    "GlobalOfferType",
    "PackageBuyCount",
    "PackageBuyCountsResponse",
    "PayPrivateOfferRequest",
    "PayPrivateOfferResponse",
    "PrivateOffer",
    "PrivateOfferDialog",
    "PrivateOfferOption",
    "PrivateOfferResourceCost",
    "PrivateOfferState",
    "PrivateOfferVisualButton",
    "Event",
    "Kingdom",
    "PackageBuyType",
    "ShopService",
]


if not TYPE_CHECKING:
    __getattr__ = lazy_exports(__name__, "empire_core.gamedata.ids", ("Event",))
