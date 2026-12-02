"""Unit tests for usdm.rfq.quote_check module."""

import pytest
from pydantic import ValidationError

from usdm.rfq.quote_check import QuoteMismatchError
from usdm.rfq.quote_check import verify_quote as verify_quote_with_assets
from usdm.rfq.types import CollateralAsset, RfqRequest, RfqResponse, Side

TEST_BENEFACTOR = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
OTHER_TOKEN = "0x0000000000000000000000000000000000000bad"
SIZE = 1000
USDC_UNITS = SIZE * 10**6
USDM_UNITS = SIZE * 10**18
KNOWN_ASSETS = {"USDC": CollateralAsset(address=USDC, decimals=6)}


def verify_quote(request: RfqRequest, quote: RfqResponse) -> None:
    verify_quote_with_assets(request, quote, KNOWN_ASSETS)


def make_request(side: Side = Side.MINT, **overrides) -> RfqRequest:
    return RfqRequest(side=side, size=float(SIZE), benefactor=TEST_BENEFACTOR, **overrides)


def make_quote(
    side: Side = Side.MINT,
    asset: str = USDC,
    collateral_amount: int = USDC_UNITS,
    usdm_amount: int = USDM_UNITS,
) -> RfqResponse:
    return RfqResponse(
        rfq_id="rfq-1",
        pair="USDC/USDm",
        side=side,
        size=float(SIZE),
        collateral_asset_address=asset,
        collateral_amount=str(collateral_amount),
        usdm_amount=str(usdm_amount),
        gas="21000",
    )


class TestVerifyQuoteAccepts:
    @pytest.mark.parametrize("side", [Side.MINT, Side.REDEEM])
    def test_should_accept_quote_matching_request_at_par(self, side):
        verify_quote(make_request(side), make_quote(side))

    def test_should_accept_collateral_address_in_any_case(self):
        verify_quote(make_request(), make_quote(asset=USDC.lower()))

    def test_should_accept_mint_quote_within_slippage(self):
        quote = make_quote(
            collateral_amount=USDC_UNITS * 10_050 // 10_000,
            usdm_amount=USDM_UNITS * 9_950 // 10_000,
        )
        verify_quote(make_request(), quote)

    def test_should_accept_quote_better_than_par(self):
        quote = make_quote(collateral_amount=USDC_UNITS - 1, usdm_amount=USDM_UNITS + 1)
        verify_quote(make_request(), quote)

    def test_should_use_caller_supplied_collateral_for_unknown_pair(self):
        request = make_request(
            pair="XYZ/USDm",
            collateral=CollateralAsset(address=OTHER_TOKEN, decimals=18),
        )
        verify_quote(
            request, make_quote(asset=OTHER_TOKEN, collateral_amount=USDM_UNITS)
        )


class TestVerifyQuoteRejects:
    def test_should_reject_quote_for_other_side(self):
        with pytest.raises(QuoteMismatchError, match="side"):
            verify_quote(make_request(Side.MINT), make_quote(Side.REDEEM))

    def test_should_reject_quote_for_other_collateral_asset(self):
        with pytest.raises(QuoteMismatchError, match="collateral asset"):
            verify_quote(make_request(), make_quote(asset=OTHER_TOKEN))

    def test_should_reject_mint_quote_charging_more_collateral_than_slippage_allows(self):
        quote = make_quote(collateral_amount=USDC_UNITS * 10_051 // 10_000)
        with pytest.raises(QuoteMismatchError, match="asks for .* collateral"):
            verify_quote(make_request(), quote)

    def test_should_reject_mint_quote_giving_less_usdm_than_slippage_allows(self):
        quote = make_quote(usdm_amount=USDM_UNITS * 9_949 // 10_000)
        with pytest.raises(QuoteMismatchError, match="gives .* USDm"):
            verify_quote(make_request(), quote)

    def test_should_reject_redeem_quote_taking_more_usdm_than_slippage_allows(self):
        quote = make_quote(Side.REDEEM, usdm_amount=USDM_UNITS * 2)
        with pytest.raises(QuoteMismatchError, match="asks for .* USDm"):
            verify_quote(make_request(Side.REDEEM), quote)

    def test_should_reject_redeem_quote_giving_less_collateral_than_slippage_allows(self):
        quote = make_quote(Side.REDEEM, collateral_amount=1)
        with pytest.raises(QuoteMismatchError, match="gives .* collateral"):
            verify_quote(make_request(Side.REDEEM), quote)

    def test_should_reject_any_deviation_when_slippage_is_zero(self):
        quote = make_quote(usdm_amount=USDM_UNITS - 1)
        with pytest.raises(QuoteMismatchError):
            verify_quote(make_request(max_slippage_bps=0), quote)

    def test_should_refuse_pair_with_unknown_collateral_and_no_override(self):
        with pytest.raises(QuoteMismatchError, match="No known collateral"):
            verify_quote(make_request(pair="XYZ/USDm"), make_quote())

    @pytest.mark.parametrize(
        "overrides",
        [{"collateral_amount": 0}, {"collateral_amount": -1}, {"usdm_amount": -1}],
    )
    def test_should_reject_non_positive_amounts(self, overrides):
        with pytest.raises(QuoteMismatchError, match="positive"):
            verify_quote(make_request(), make_quote(**overrides))

    def test_should_be_a_value_error_so_the_cli_reports_it(self):
        assert issubclass(QuoteMismatchError, ValueError)


class TestCollateralAssetValidation:
    @pytest.mark.parametrize(
        "address, decimals",
        [("0x1234", 6), ("not-an-address", 6), (USDC, -1), (USDC, 37)],
    )
    def test_should_reject_malformed_collateral_asset(self, address, decimals):
        with pytest.raises(ValidationError):
            CollateralAsset(address=address, decimals=decimals)


class TestRfqRequestSlippageBounds:
    @pytest.mark.parametrize("bps", [-1, 10_000])
    def test_should_reject_slippage_outside_valid_range(self, bps):
        with pytest.raises(ValidationError):
            make_request(max_slippage_bps=bps)
