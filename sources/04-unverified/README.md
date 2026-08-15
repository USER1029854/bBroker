# Unverified contracts

These addresses were reached while mapping the bBroker (FlapTaxTokenV3) graph but have
**no published source** on the block explorer as of 2026-08-15. No `.sol` files exist for
them in this repository for that reason — there is nothing to check in. This directory
exists so the gap is visible in the tree, not just in the report prose.

| Contract | Address | Role | Why it matters |
|---|---|---|---|
| `ADMIN_IMPL` | `0x4eaa85438001a02014c6f61dd993883f6674c90b` | TaxProcessor delegatecalls here for `initialize()`, every `onlyOwner` setter, and `withdrawAll(token, to)` | Circumstantial match to `TaxProcessorAdminImpl` in the verified `TaxProcessorUniV2` bundle (same constructor signature, deployed via `new` from the same constructor that stores this address as an immutable) — but that is not a cryptographic bytecode match. See `../02-downstream/TaxProcessorUniV2-implementation/`. |
| `DISPATCH_IMPL` | `0x54f66a84d50eff0b0a2b4e1fa3806567149fdcce` | TaxProcessor delegatecalls here for `dispatch()` and the tax-processing path | Same circumstantial-match caveat as `ADMIN_IMPL`, against `TaxProcessorV2DispatchImpl` in the same bundle. |
| `marketAddress` | `0x421104a972c49e593778cc1d73060cf1dc2b9c14` | Receiver for the "market" share of processed tax; already holds real historical flow (303.26 quote tokens routed here to date) | 500 bytes of bytecode, no source at all. Genuinely opaque — could be a simple forwarder or something with logic. |
| SwapRegistry implementation | `0x9a681bc1350636bbf81085207cde7485daa67a65` | Logic behind the verified `SwapRegistry` `TransparentUpgradeableProxy` (see `../03-upstream/SwapRegistry/`) | Currently dormant for this specific token (`converter == address(0)`), but the proxy's admin can point it anywhere, verified or not, at any time. |

Bytecode for each of these can be pulled fresh with:

```
curl -s -X POST https://bsc-rpc.publicnode.com -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"eth_getCode","params":["<ADDRESS>","latest"]}'
```

or re-checked for verification status via Etherscan's unified API:

```
https://api.etherscan.io/v2/api?chainid=56&module=contract&action=getsourcecode&address=<ADDRESS>&apikey=<KEY>
```
