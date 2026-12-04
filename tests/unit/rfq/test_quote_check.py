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
    gas: str = "0.713",
    pair: str = "USDC/USDm",
) -> RfqResponse:
    return RfqResponse(
        rfq_id="rfq-1",
        pair=pair,
        side=side,
        size=float(SIZE),
        collateral_asset_address=asset,
        collateral_amount=str(collateral_amount),
        usdm_amount=str(usdm_amount),
        gas=gas,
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
            request,
            make_quote(asset=OTHER_TOKEN, collateral_amount=USDM_UNITS, pair="XYZ/USDm"),
        )


class TestVerifyQuoteGasFee:
    """Live quotes deduct the gas fee from the side the caller receives."""

    def test_should_accept_live_mint_quote_with_gas_deducted_from_usdm(self):
        live = RfqResponse(
            rfq_id="live-mint",
            pair="USDC/USDm",
            side=Side.MINT,
            size=100,
            collateral_asset_address=USDC,
            collateral_amount="100000000",
            usdm_amount="99286886400000000000",
            gas="0.713",
        )
        request = RfqRequest(side=Side.MINT, size=100, benefactor=TEST_BENEFACTOR)
        verify_quote(request, live)

    def test_should_accept_live_redeem_quote_with_gas_deducted_from_collateral(self):
        live = RfqResponse(
            rfq_id="live-redeem",
            pair="USDC/USDm",
            side=Side.REDEEM,
            size=100,
            collateral_asset_address=USDC,
            collateral_amount="99286886",
            usdm_amount="100000000000000000000",
            gas="0.713",
        )
        request = RfqRequest(side=Side.REDEEM, size=100, benefactor=TEST_BENEFACTOR)
        verify_quote(request, live)

    def test_should_reject_quote_whose_gas_exceeds_the_cap(self):
        with pytest.raises(QuoteMismatchError, match="exceeds the maximum"):
            verify_quote(make_request(), make_quote(gas="5.01"))

    def test_should_honour_a_caller_supplied_gas_cap(self):
        with pytest.raises(QuoteMismatchError, match="exceeds the maximum"):
            verify_quote(make_request(max_gas_fee="0.5"), make_quote(gas="0.713"))

    def test_should_reject_gas_above_the_default_share_of_size(self):
        request = RfqRequest(side=Side.MINT, size=10, benefactor=TEST_BENEFACTOR)
        quote = make_quote(
            collateral_amount=10 * 10**6, usdm_amount=5 * 10**18, gas="5"
        )
        with pytest.raises(QuoteMismatchError, match="bps of the requested size"):
            verify_quote(request, quote)

    def test_should_accept_gas_at_the_share_of_size_limit(self):
        request = RfqRequest(side=Side.MINT, size=10, benefactor=TEST_BENEFACTOR)
        quote = make_quote(
            collateral_amount=10 * 10**6, usdm_amount=9 * 10**18, gas="1"
        )
        verify_quote(request, quote)

    def test_should_honour_a_caller_supplied_gas_share(self):
        request = make_request(max_gas_fee_bps=5)
        with pytest.raises(QuoteMismatchError, match="bps of the requested size"):
            verify_quote(request, make_quote(gas="0.713"))

    @pytest.mark.parametrize("gas", ["-0.1", "NaN", "abc"])
    def test_should_reject_invalid_gas_values(self, gas):
        with pytest.raises(QuoteMismatchError, match="gas"):
            verify_quote(make_request(), make_quote(gas=gas))

    def test_should_not_let_gas_cover_a_short_payout_beyond_the_fee(self):
        quote = make_quote(usdm_amount=USDM_UNITS - 2 * 10**18, gas="0.713")
        with pytest.raises(QuoteMismatchError, match="after gas"):
            verify_quote(make_request(max_slippage_bps=0), quote)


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
        quote = make_quote(usdm_amount=USDM_UNITS * 9_949 // 10_000, gas="0")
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
        quote = make_quote(usdm_amount=USDM_UNITS - 1, gas="0")
        with pytest.raises(QuoteMismatchError):
            verify_quote(make_request(max_slippage_bps=0), quote)

    def test_should_refuse_pair_with_unknown_collateral_and_no_override(self):
        with pytest.raises(QuoteMismatchError, match="No known collateral"):
            verify_quote(make_request(pair="XYZ/USDm"), make_quote(pair="XYZ/USDm"))

    @pytest.mark.parametrize(
        "overrides",
        [{"collateral_amount": 0}, {"collateral_amount": -1}, {"usdm_amount": -1}],
    )
    def test_should_reject_non_positive_amounts(self, overrides):
        with pytest.raises(QuoteMismatchError, match="must be positive"):
            verify_quote(make_request(), make_quote(**overrides))

    @pytest.mark.parametrize(
        "field", ["collateral_amount", "usdm_amount"]
    )
    def test_should_reject_malformed_amount_with_quote_mismatch(self, field):
        quote = make_quote().model_copy(update={field: "1.5e21"})
        with pytest.raises(QuoteMismatchError, match="not an integer amount"):
            verify_quote(make_request(), quote)

    def test_should_reject_quote_for_other_pair(self):
        quote = make_quote().model_copy(update={"pair": "USDT/USDm"})
        with pytest.raises(QuoteMismatchError, match="pair"):
            verify_quote(make_request(), quote)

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


class TestRfqRequestGasCap:
    def test_should_reject_negative_gas_cap(self):
        with pytest.raises(ValidationError):
            make_request(max_gas_fee="-1")

    @pytest.mark.parametrize("bps", [-1, 10_000])
    def test_should_reject_gas_share_outside_valid_range(self, bps):
        with pytest.raises(ValidationError):
            make_request(max_gas_fee_bps=bps)


class TestRfqRequestSlippageBounds:
    @pytest.mark.parametrize("bps", [-1, 10_000])
    def test_should_reject_slippage_outside_valid_range(self, bps):
        with pytest.raises(ValidationError):
            make_request(max_slippage_bps=bps)
