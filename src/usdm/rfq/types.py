from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field


class Side(str, Enum):
    MINT = "MINT"
    REDEEM = "REDEEM"


DEFAULT_MAX_SLIPPAGE_BPS = 50
DEFAULT_MAX_GAS_FEE = Decimal("5")  # in units of the pair, e.g. USD
DEFAULT_MAX_GAS_FEE_BPS = 1_000  # gas may be at most 10% of the requested size
MAX_TOKEN_DECIMALS = 36


class CollateralAsset(BaseModel):
    """Collateral token the caller expects a quote to use."""

    address: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    decimals: int = Field(ge=0, le=MAX_TOKEN_DECIMALS)


class RfqRequest(BaseModel):
    """Parameters for requesting an RFQ quote.

    ``collateral``, ``max_slippage_bps``, ``max_gas_fee`` and
    ``max_gas_fee_bps`` are not sent to the RFQ service.
    The client uses them to check the quote before signing it.
    """

    pair: str = "USDC/USDm"  # default pair
    type_: str = "ALGO"  # quote type
    side: Side
    size: float  # human-readable amount
    benefactor: str
    collateral: CollateralAsset | None = None  # defaults by pair symbol
    max_slippage_bps: int = Field(default=DEFAULT_MAX_SLIPPAGE_BPS, ge=0, lt=10_000)
    max_gas_fee: Decimal = Field(default=DEFAULT_MAX_GAS_FEE, ge=0)
    max_gas_fee_bps: int = Field(default=DEFAULT_MAX_GAS_FEE_BPS, ge=0, lt=10_000)


class RfqResponse(BaseModel):
    """RFQ quote response from API."""

    rfq_id: str
    pair: str
    side: Side
    size: float | str
    collateral_asset: str = Field(alias="collateral_asset_address")  # address
    collateral_amount: str  # base units string - DO NOT convert
    usdm_amount: str
    gas: str  # quoted gas as string
