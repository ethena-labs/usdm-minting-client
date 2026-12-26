# USDm Minting Client

A lightweight Python library and CLI for minting and redeeming USDm via RFQ endpoints.

## Installation

```bash
pip install .
```

## Configuration

Configuration is loaded from environment variables (with `USDM_` prefix) or a `.env` file.

### Required

| Variable | Description |
|----------|-------------|
| `USDM_RPC_URL` | Ethereum RPC endpoint URL |
| `USDM_PRIVATE_KEY` | Private key for signing (0x-prefixed, 64 hex chars) |

### Optional

| Variable | Description | Default |
|----------|-------------|---------|
| `USDM_API_URL` | RFQ API base URL | `https://public.api.megausd.money/` |
| `USDM_MINTING_CONTRACT` | USDm minting contract address (used for EIP-712 and allowances) | `0xE0406beE6D58bCd7C1cA78191b6fde9CA060F6f2` |
| `USDM_USDC_ADDRESS` | USDC address the quote check expects for `USDC/...` pairs | `0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48` (mainnet) |

### Example `.env`

```bash
USDM_RPC_URL=https://eth-mainnet.g.alchemy.com/v2/YOUR_KEY
USDM_PRIVATE_KEY=0x...
```

## CLI Usage

### Mint USDm

```bash
usdm mint --size 1000
```

### Redeem USDm

```bash
usdm redeem --size 1000
```

### Auto-Approve Allowance

Automatically approve the required allowance before minting/redeeming (the
collateral for a mint, USDm for a redeem):

```bash
usdm mint --size 1000 --auto-approve
usdm redeem --size 1000 --auto-approve
```

### Dry Run

Build and sign an order without submitting:

```bash
usdm mint --size 1000 --dry-run
usdm redeem --size 1000 --dry-run
```

### Check/Approve Allowance

```bash
usdm allowance check --token 0x...
usdm allowance approve --token 0x... --amount 1000000000
```

## Library Usage

### Installation

Install from git:

```bash
pip install git+https://github.com/ethena-labs/usdm-minting-client.git
```

Or add to `requirements.txt`:

```
usdm-minting-client @ git+https://github.com/ethena-labs/usdm-minting-client.git
```

Or add to `pyproject.toml`:

```toml
dependencies = [
    "usdm-minting-client @ git+https://github.com/ethena-labs/usdm-minting-client.git",
]
```

### Example

```python
import asyncio

from usdm.config import Settings
from usdm.rfq.flow import submit_and_wait
from usdm.rfq.types import RfqRequest, Side

settings = Settings()
benefactor = "0xYourAddress"

request = RfqRequest(side=Side.MINT, size=1000, benefactor=benefactor)
result = asyncio.run(submit_and_wait(settings, request, benefactor))
print(result.tx_hash)
```

If you build orders yourself with `build_order`, call
`usdm.rfq.quote_check.verify_quote(request, quote, known_collateral_assets(settings))`
before `sign_order`.

## Quote checks

The RFQ service chooses the collateral asset and both amounts in a quote, and
a signed order lets the minting contract move exactly those amounts. Before
signing, the client checks the quote against your request and raises
`QuoteMismatchError` (a `ValueError`) without signing if:

- the quote's side differs from the requested side;
- the quote's collateral asset is not the one you expect;
- the quote's pair differs from the requested pair;
- the quoted gas fee (`gas`, in pair units) exceeds `max_gas_fee` (default 5)
  or `max_gas_fee_bps` of the requested size (default 1000, i.e. 10%);
- either quoted amount is not a positive integer;
- you would pay more than the requested `size` (at a 1:1 price) plus
  `max_slippage_bps`, or receive less than `size` minus the quoted gas fee,
  minus `max_slippage_bps`.

The service deducts the gas fee from the side you receive, so a 100 USDC mint
with a 0.713 gas fee yields about 99.287 USDm.

The expected collateral asset comes from the pair symbol: `USDC` maps to
`USDM_USDC_ADDRESS` (mainnet USDC by default; set it on any other network).
Only 6-decimal USDC is supported this way. For any other pair or token, pass
`collateral` explicitly. Neither field is sent
to the RFQ service:

```python
from decimal import Decimal

from usdm.rfq.types import CollateralAsset, RfqRequest, Side

request = RfqRequest(
    pair="USDC/USDm",
    side=Side.MINT,
    size=1000,
    benefactor=benefactor,
    collateral=CollateralAsset(address="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", decimals=6),
    max_slippage_bps=50,  # default: 0.5%
    max_gas_fee=Decimal("5"),  # default
    max_gas_fee_bps=1000,  # default: gas at most 10% of size
)
```

From the CLI:

```bash
usdm mint --size 1000 --max-slippage-bps 25 --max-gas-fee 2 --max-gas-fee-bps 500
```

## Requirements

- Python >= 3.10
- Ethereum mainnet RPC access
- Private key for signing

## License

MIT
