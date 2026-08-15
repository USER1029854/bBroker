# bBroker (FlapTaxTokenV3) &mdash; contract security mapping

Defensive security mapping of the bBroker token (`0xf1969f437fe3c485468fb17b0d9861c24dcd7777`,
BNB Smart Chain) and the full graph of contracts it's wired to: everything it depends on
downstream, everything that holds authority over it upstream, every proxy resolved to the
code that actually runs, and the live on-chain state as read on 2026-08-15 (block
~116,120,631).

This is a mapping exercise, not an audit &mdash; it deliberately does not assess
exploitability or severity. It exists so a subsequent audit doesn't miss a contract it
never looked at.

**[Read the full report](./report/bbroker-contract-graph.html)** &mdash; open the HTML file
directly in a browser for the complete write-up, diagram, and tables. Everything below is a
directory guide to the supporting material.

## Headline findings

- The listing name "bBroker / SPCXB" describes a *trading pair*, not one token's two names.
  On-chain, the target's `name()`/`symbol()` both read `"bBroker"`. `SPCXB` ("SpaceX") is a
  separate token on the other side of its only liquidity pool.
- `startMigration()`/`finalizeMigration()` do not move funds or set any destination address
  &mdash; verified directly from source. They only flip an internal state enum.
- The target's own `owner()` is already the zero address; its own privileged functions are
  permanently dead.
- Real, live authority sits one hop upstream in a proxy called **Portal**, which outright
  owns both the TaxProcessor and Dividend contracts the target depends on.
- The pool's other asset (`SpaceX` / `SPCXB`) is an upgradeable `SecuritiesToken` with an
  **uncapped `mint()`**, reachable by 3 distinct EOAs once two wrapper-wallet proxies are
  resolved to their real owner/operator keys, and its logic can be swapped by a single EOA
  controlling its upgrade beacon &mdash; a beacon confirmed shared with at least one sibling
  deployment (GMEB) too. None of this is visible from the target's own code.
- 98.11% of the LP tokens in the main pool are burned to the dead address; the pool itself
  is a genuine PancakeSwap V2 pair created through the real factory.
- The shared token implementation (`0x024f18294970b5c76c0691b87f138a0317156422`) is
  confirmed **byte-identical**, not just similarly-sourced, across all 4 named sibling
  deployments (bBroker, GMEB, MAX, MarsCoin). Their tax/dividend machinery is *not*
  uniformly shared &mdash; only GMEB reuses bBroker's exact TaxProcessor/Dividend instances.

Full detail, live-state tables, and an 11-item explicit gap list (what couldn't be resolved
and what it might be hiding) are in the report.

## Directory guide

```
report/
  bbroker-contract-graph.html   the full mapping report (self-contained, open in a browser)

data/
  addresses.json                structured registry of every resolved address: role, type,
                                 verification status, owner/admin chain, role holders
  live-state/                   raw eth_call snapshots for the target clone and TaxProcessor
  event-logs/                   methodology + result of the on-chain ownership/migration
                                 history search (came back empty within the range covered
                                 by available RPC archive windows &mdash; see report gap #1)

sources/
  01-target/                    FlapTaxTokenV3 &mdash; the shared implementation behind the
                                 target clone and all 4 named siblings
  02-downstream/                TaxProcessorUniV2, Dividend, the PancakePair LP, the
                                 GnosisSafe fee-receiver shell &mdash; everything the target
                                 calls, references, or hands tax revenue to
  03-upstream/                  Portal, SwapRegistry, and the full SpaceX/SPCXB
                                 quote-token stack (BeaconProxy, UpgradeableBeacon,
                                 SecuritiesToken, Compliance, PauseManager, and the two
                                 issuer wallet contracts) &mdash; everything that holds power
                                 over the target without being the target
  04-unverified/                README only &mdash; addresses reached during mapping that have
                                 no published source, with why each one matters
  05-siblings/                  TaxProcessorUniV2/Dividend source for the MAX and MarsCoin
                                 sibling deployments, which run separate implementations
                                 from bBroker's own (GMEB shares bBroker's exactly, so isn't
                                 duplicated here)

tools/
  rpc.py                        keccak-256 selector helper + eth_call/eth_getCode/
                                 eth_getStorageAt wrapper against public BSC RPC endpoints
  getlogs.py                    chunked eth_getLogs helper (public free-tier RPC endpoints
                                 cap block ranges per call; this works around that)
```

## Method

- Etherscan V2 unified API (`chainid=56`) for verified source (`module=contract&action=
  getsourcecode`) &mdash; the `proxy`, `account`, and `logs` modules returned "Free API access
  is not supported for this chain" on the key used for this pass, so all live state and
  event history came from direct RPC calls instead.
- Public BSC JSON-RPC (`bsc-rpc.publicnode.com`, `bsc.drpc.org`, `bsc.rpc.blxrbdn.com`) for
  `eth_call`, `eth_getCode`, `eth_getStorageAt`, and chunked `eth_getLogs`.
- Every proxy pattern (EIP-1167 minimal clones, EIP-1967 transparent/UUPS proxies, and
  beacon proxies) was decoded from raw bytecode/storage slots and cross-checked against
  what Etherscan reports, rather than trusting either source alone &mdash; the two disagree
  in places (Etherscan doesn't set its `Proxy`/`Implementation` fields for the EIP-1167
  clones used throughout this stack, even though it does resolve and display their
  underlying source).
- Every address encountered was classified as EOA, contract, or clone before being treated
  as an endpoint worth stopping at.
