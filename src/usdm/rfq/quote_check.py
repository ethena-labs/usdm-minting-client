"""Check an RFQ quote against the caller's request before it is signed.

The RFQ service chooses the asset and both amounts in a quote. A signed order
authorises the minting contract to move exactly those amounts, so the client
must refuse to sign a quote that does not match what the caller asked for.
"""

from collections.abc import Mapping
from decimal import Decimal

from usdm.config import Settings
from usdm.rfq.types import CollateralAsset, RfqRequest, RfqResponse, Side

USDM_DECIMALS = 18
USDC_DECIMALS = 6
BPS_DENOMINATOR = 10_000


class QuoteMismatchError(ValueError):
    """Raised when a quote does not match the caller's request."""


def known_collateral_assets(settings: Settings) -> dict[str, CollateralAsset]:
    """Collateral assets the quote check expects, keyed by pair symbol.

    Only 6-decimal USDC is supported via settings; for a token with other
    decimals, set ``RfqRequest.collateral`` explicitly.
    """
    return {
        "USDC": CollateralAsset(address=settings.usdc_address, decimals=USDC_DECIMALS)
    }


def expected_collateral(
    request: RfqRequest, known_assets: Mapping[str, CollateralAsset]
) -> CollateralAsset:
    if request.collateral is not None:
        return request.collateral
    symbol = request.pair.split("/")[0]
    asset = known_assets.get(symbol)
    if asset is None:
        raise QuoteMismatchError(
            f"No known collateral asset for pair {request.pair!r}; "
            "set RfqRequest.collateral to the asset you expect"
        )
    return asset


def _to_base_units(amount: Decimal, decimals: int) -> Decimal:
    return amount * (Decimal(10) ** decimals)


def _quoted_gas_fee(request: RfqRequest, quote: RfqResponse) -> Decimal:
    try:
        gas = Decimal(str(quote.gas))
    except ArithmeticError as exc:
        raise QuoteMismatchError(f"Quote gas {quote.gas!r} is not a number") from exc
    if not gas.is_finite() or gas < 0:
        raise QuoteMismatchError(f"Quote gas {quote.gas!r} is not a valid fee")
    if gas > request.max_gas_fee:
        raise QuoteMismatchError(
            f"Quote gas fee {gas} exceeds the maximum {request.max_gas_fee}"
        )
    size = Decimal(str(request.size))
    proportional_cap = size * request.max_gas_fee_bps / BPS_DENOMINATOR
    if gas > proportional_cap:
        raise QuoteMismatchError(
            f"Quote gas fee {gas} is more than {request.max_gas_fee_bps} bps "
            f"of the requested size {request.size}"
        )
    return gas


def _quoted_base_units(name: str, value: str) -> int:
    try:
        amount = int(value)
    except ValueError as exc:
        raise QuoteMismatchError(
            f"Quote {name} {value!r} is not an integer amount"
        ) from exc
    if amount <= 0:
        raise QuoteMismatchError(f"Quote {name} must be positive, got {amount}")
    return amount


def _check_paid(name: str, quoted: int, expected: Decimal, slippage_bps: int) -> None:
    ceiling = expected * (BPS_DENOMINATOR + slippage_bps) / BPS_DENOMINATOR
    if quoted > ceiling:
        raise QuoteMismatchError(
            f"Quote asks for {quoted} {name}, more than the {ceiling:.0f} "
            f"allowed for the requested size"
        )


def _check_received(
    name: str, quoted: int, expected: Decimal, slippage_bps: int
) -> None:
    floor = expected * (BPS_DENOMINATOR - slippage_bps) / BPS_DENOMINATOR
    if quoted < floor:
        raise QuoteMismatchError(
            f"Quote gives {quoted} {name}, less than the {floor:.0f} "
            f"allowed for the requested size after gas"
        )


def verify_quote(
    request: RfqRequest,
    quote: RfqResponse,
    known_assets: Mapping[str, CollateralAsset],
) -> None:
    """Raise QuoteMismatchError unless the quote matches the request.

    ``known_assets`` maps a pair's collateral symbol to the expected asset; it
    is used when ``request.collateral`` is not set; build it from settings
    with ``known_collateral_assets(settings)``.

    Checks the side, the pair, the collateral asset, the gas fee, and both
    amounts.
    Amounts are compared with the requested size at a 1:1 price, within
    ``request.max_slippage_bps``: the amount the caller pays may not exceed
    the size by more than that, and the amount the caller receives may not
    fall short of the size minus the quoted gas fee by more than that. The
    quoted gas fee may not exceed ``request.max_gas_fee``, nor
    ``request.max_gas_fee_bps`` of the requested size.
    """
    if quote.side != request.side:
        raise QuoteMismatchError(
            f"Quote side {quote.side.value} does not match requested side "
            f"{request.side.value}"
        )

    if quote.pair.lower() != request.pair.lower():
        raise QuoteMismatchError(
            f"Quote pair {quote.pair} does not match requested pair {request.pair}"
        )

    collateral = expected_collateral(request, known_assets)
    if quote.collateral_asset.lower() != collateral.address.lower():
        raise QuoteMismatchError(
            f"Quote collateral asset {quote.collateral_asset} does not match "
            f"expected {collateral.address}"
        )

    slippage_bps = request.max_slippage_bps
    collateral_quoted = _quoted_base_units("collateral_amount", quote.collateral_amount)
    usdm_quoted = _quoted_base_units("usdm_amount", quote.usdm_amount)
    size = Decimal(str(request.size))
    received_size = size - _quoted_gas_fee(request, quote)

    if request.side == Side.MINT:
        _check_paid(
            "collateral",
            collateral_quoted,
            _to_base_units(size, collateral.decimals),
            slippage_bps,
        )
        _check_received(
            "USDm", usdm_quoted, _to_base_units(received_size, USDM_DECIMALS), slippage_bps
        )
    else:
        _check_paid(
            "USDm", usdm_quoted, _to_base_units(size, USDM_DECIMALS), slippage_bps
        )
        _check_received(
            "collateral",
            collateral_quoted,
            _to_base_units(received_size, collateral.decimals),
            slippage_bps,
        )
