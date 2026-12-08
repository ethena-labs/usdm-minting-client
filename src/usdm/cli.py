import argparse
import asyncio
import json
import logging
import sys
from decimal import Decimal

from eth_account import Account

from usdm.allowances import get_allowance, send_approve_tx, wait_for_receipt
from usdm.config import Settings
from usdm.rfq.client import RfqError
from usdm.rfq.flow import AllowanceInsufficientError, dry_run, submit_and_wait
from usdm.rfq.types import (
    DEFAULT_MAX_GAS_FEE,
    DEFAULT_MAX_GAS_FEE_BPS,
    DEFAULT_MAX_SLIPPAGE_BPS,
    RfqRequest,
    Side,
)
from usdm.rpc import get_web3


def _add_quote_check_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--max-slippage-bps",
        type=int,
        default=DEFAULT_MAX_SLIPPAGE_BPS,
        help="Refuse quotes more than this many bps worse than 1:1 (default 50)",
    )
    parser.add_argument(
        "--max-gas-fee",
        type=Decimal,
        default=DEFAULT_MAX_GAS_FEE,
        help="Refuse quotes whose gas fee exceeds this, in pair units (default 5)",
    )
    parser.add_argument(
        "--max-gas-fee-bps",
        type=int,
        default=DEFAULT_MAX_GAS_FEE_BPS,
        help="Refuse quotes whose gas fee exceeds this share of --size (default 1000)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="usdm")
    subparsers = parser.add_subparsers(dest="command", required=True)

    allowance = subparsers.add_parser("allowance")
    allowance_sub = allowance.add_subparsers(dest="action", required=True)

    check = allowance_sub.add_parser("check")
    check.add_argument("--token", required=True)
    check.add_argument("--spender")

    approve = allowance_sub.add_parser("approve")
    approve.add_argument("--token", required=True)
    approve.add_argument("--spender")
    approve.add_argument("--amount", required=True)

    mint = subparsers.add_parser("mint")
    mint.add_argument("--size", required=True, type=float)
    _add_quote_check_arguments(mint)
    mint.add_argument("--beneficiary")
    mint.add_argument("--auto-approve", action="store_true")
    mint.add_argument("--receipt-timeout", type=int, default=120)
    mint.add_argument(
        "--dry-run", action="store_true", help="Build and sign order without submitting"
    )
    mint.add_argument(
        "--verbose", "-v", action="store_true", help="Enable verbose logging"
    )

    redeem = subparsers.add_parser("redeem")
    redeem.add_argument("--size", required=True, type=float)
    _add_quote_check_arguments(redeem)
    redeem.add_argument("--beneficiary")
    redeem.add_argument("--auto-approve", action="store_true")
    redeem.add_argument("--receipt-timeout", type=int, default=120)
    redeem.add_argument(
        "--dry-run", action="store_true", help="Build and sign order without submitting"
    )
    redeem.add_argument(
        "--verbose", "-v", action="store_true", help="Enable verbose logging"
    )

    return parser


async def _handle_rfq_command(args: argparse.Namespace, side: Side) -> int:
    if getattr(args, "verbose", False):
        logging.basicConfig(
            level=logging.INFO,
            format="%(name)s - %(levelname)s - %(message)s",
        )
    try:
        settings = Settings()
        benefactor = Account.from_key(settings.private_key).address
        request = RfqRequest(
            side=side,
            size=args.size,
            benefactor=benefactor,
            max_slippage_bps=getattr(args, "max_slippage_bps", DEFAULT_MAX_SLIPPAGE_BPS),
            max_gas_fee=getattr(args, "max_gas_fee", DEFAULT_MAX_GAS_FEE),
            max_gas_fee_bps=getattr(args, "max_gas_fee_bps", DEFAULT_MAX_GAS_FEE_BPS),
            beneficiary=args.beneficiary,
        )

        if args.dry_run:
            result = await dry_run(
                settings,
                request,
                benefactor,
                beneficiary=args.beneficiary,
            )
            output = {
                "rfq": result.rfq,
                "order": result.order,
                "signature": result.signature,
                "signer": result.signer,
                "domain": result.domain,
            }
            print(json.dumps(output, indent=2))
            return 0

        result = await submit_and_wait(
            settings,
            request,
            benefactor,
            beneficiary=args.beneficiary,
            auto_approve=args.auto_approve,
            receipt_timeout=args.receipt_timeout,
        )
        status = "success" if result.receipt_status == 1 else "reverted"
        print(f"rfq_id: {result.rfq_id}")
        print(f"tx_hash: {result.tx_hash}")
        print(f"status: {status}")
        if result.requoted:
            print("requoted: true")
        return 0
    except (AllowanceInsufficientError, RfqError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"error: unexpected failure: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mint":
        return asyncio.run(_handle_rfq_command(args, Side.MINT))

    if args.command == "redeem":
        return asyncio.run(_handle_rfq_command(args, Side.REDEEM))

    settings = Settings()
    w3 = get_web3(settings)
    owner = Account.from_key(settings.private_key).address
    spender = args.spender or settings.minting_contract
    if not spender:
        raise SystemExit("spender not provided and no default configured")

    if args.command == "allowance" and args.action == "check":
        current = get_allowance(w3, args.token, owner, spender)
        print(current)
        return 0

    if args.command == "allowance" and args.action == "approve":
        amount = int(args.amount)
        tx_hash = send_approve_tx(w3, settings.private_key, args.token, spender, amount)
        wait_for_receipt(w3, tx_hash)
        print(tx_hash)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
