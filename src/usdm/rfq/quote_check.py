"""Check an RFQ quote against the caller's request before it is signed.

The RFQ service chooses the asset and both amounts in a quote. A signed order
authorises the minting contract to move exactly those amounts, so the client
must refuse to sign a quote that does not match what the caller asked for.
"""

from decimal import Decimal

from usdm.rfq.types import CollateralAsset, RfqRequest, RfqResponse, Side

USDM_DECIMALS = 18
BPS_DENOMINATOR = 10_000


KNOWN_COLLATERAL_ASSETS: dict[str, CollateralAsset] = {
    "USDC": CollateralAsset(
        address="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", decimals=6
    ),
}


class QuoteMismatchError(ValueError):
    """Raised when a quote does not match the caller's request."""


def expected_collateral(request: RfqRequest) -> CollateralAsset:
    if request.collateral is not None:
        return request.collateral
    symbol = request.pair.split("/")[0]
    asset = KNOWN_COLLATERAL_ASSETS.get(symbol)
    if asset is None:
        raise QuoteMismatchError(
            f"No known collateral asset for pair {request.pair!r}; "
            "set RfqRequest.collateral to the asset you expect"
        )
    return asset


def _to_base_units(size: float, decimals: int) -> Decimal:
    return Decimal(str(size)) * (Decimal(10) ** decimals)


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
            f"allowed for the requested size"
        )


def verify_quote(request: RfqRequest, quote: RfqResponse) -> None:
    """Raise QuoteMismatchError unless the quote matches the request.

    Checks the side, the collateral asset, and both amounts. Amounts are
    compared with the requested size at a 1:1 price, within
    ``request.max_slippage_bps``: the amount the caller pays may not exceed
    the size by more than that, and the amount the caller receives may not
    fall short of it by more than that.
    """
    if quote.side != request.side:
        raise QuoteMismatchError(
            f"Quote side {quote.side.value} does not match requested side "
            f"{request.side.value}"
        )

    collateral = expected_collateral(request)
    if quote.collateral_asset.lower() != collateral.address.lower():
        raise QuoteMismatchError(
            f"Quote collateral asset {quote.collateral_asset} does not match "
            f"expected {collateral.address}"
        )

    slippage_bps = request.max_slippage_bps
    collateral_quoted = int(quote.collateral_amount)
    usdm_quoted = int(quote.usdm_amount)
    if collateral_quoted <= 0 or usdm_quoted <= 0:
        raise QuoteMismatchError(
            f"Quote amounts must be positive, got collateral {collateral_quoted} "
            f"and USDm {usdm_quoted}"
        )
    collateral_expected = _to_base_units(request.size, collateral.decimals)
    usdm_expected = _to_base_units(request.size, USDM_DECIMALS)

    if request.side == Side.MINT:
        _check_paid("collateral", collateral_quoted, collateral_expected, slippage_bps)
        _check_received("USDm", usdm_quoted, usdm_expected, slippage_bps)
    else:
        _check_paid("USDm", usdm_quoted, usdm_expected, slippage_bps)
        _check_received(
            "collateral", collateral_quoted, collateral_expected, slippage_bps
        )
