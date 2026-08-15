# bBroker (FlapTaxTokenV3) — adversarial security audit

**Scope:** code affecting protocol execution, asset movement, accounting, pricing, permissions, and
integrations across the mapped contract graph.
**Chain state referenced:** BNB Smart Chain, block ~116,127,377 (2026-08-15).
**Threat model:** fully hostile, unprivileged attacker with flash loans, atomic multi-step
transactions, Sybil addresses, cross-contract composability, and boundary inputs. Admin-key
compromise, mempool ordering / sandwiching / generic MEV, and transient spot-price distortion are
out of scope by instruction.

**Result: zero findings clear the disproportionality gate.**

Everything material that was examined and rejected is listed in the Coverage section with the
reason. Sub-threshold defects that are real but do not produce attacker gain are listed separately
so they are not lost, and are explicitly *not* counted as findings.

---

## 1. System model

### What the protocol is

`bBroker` (`0xf196…7777`) is an EIP-1167 clone of `FlapTaxTokenV3`, a fixed-supply (1e9) ERC-20
launched by the **Portal** launchpad and graduated to a single PancakeSwap V2 pair
(`0xe86f…5c5b`) quoted in **SPCXB** (`0xbe9d…03e1`), an upgradeable ERC-8056 securities token.

There is no vault, no lending, no share-issuing wrapper, and no oracle. The token's supply is
minted once in `initialize()` and never changes. The system's only mechanism is a **transfer tax
pipeline**:

```
seller ──sell──▶ mainPool
   │  1% of the transferred amount is diverted to the token contract itself
   ▼
FlapTaxTokenV3._liquidateTax(to == mainPool)          [fires on any transfer INTO mainPool]
   │  when balanceOf(token) >= liquidationThreshold
   ▼
TaxProcessorUniV2.processTaxTokens(taxAmount)         [onlyTaxToken]
   │  pulls tax tokens, splits into buckets, swaps tax token -> SPCXB on the same pair
   ▼
quote buckets: feeQuoteBalance / marketQuoteBalance / lpQuoteBalance
               / pendingDividendQuoteTokenBalance / preBondBurnFunds / commissionQuoteBalance
   │
   ▼
TaxProcessorCore.dispatch()                            [PERMISSIONLESS]
   │
   ├─▶ feeReceiver  (Gnosis Safe 3-of-4, 0x8a08…ab0e)
   ├─▶ marketAddress (0x4211…9c14)
   ├─▶ Dividend.deposit()  -> pro-rata to holders   [dividendBps == 0 on this token]
   └─▶ buyback+burn to 0x…dEaD                      [deflationBps == 0 on this token]
```

`Dividend` (`0xcdde…c12a`) is a MasterChef-style accumulator whose *share* for every address is
written from that address's **live token balance** on every transfer, via
`FlapTaxTokenV3._afterTokenTransfer -> Dividend.setShare(user, balanceOf(user))`.

### Accounting identities that must balance

There is no "backing" identity in the classic sense (no deposit receipts). The three that exist are:

1. **Token supply** — `totalSupply == 1e9 ether`, fixed; the only mint is in `initialize()`; there is
   no burn path in the token. Tax is not minted, it is *diverted* from an existing transfer.
2. **TaxProcessor quote solvency** —
   `quoteToken.balanceOf(processor) >= feeQuoteBalance + marketQuoteBalance +
   pendingDividendQuoteTokenBalance + lpQuoteBalance + preBondBurnFunds + commissionQuoteBalance`.
   Every bucket credit must be backed by quote tokens actually received.
3. **Dividend solvency** —
   `Σ_holders withdrawableDividendOf(holder) <= dividendToken.balanceOf(Dividend)`, with
   `Σ_holders userInfo[h].share == totalShares`.

### Where value enters and leaves

| Path | Direction | Gate |
|---|---|---|
| `_taxedTransfer` diversion to token contract | in | any transfer touching a registered pool |
| `processTaxTokens` pull (token → processor) | in | `onlyTaxToken`, max allowance granted by the token |
| `processBondingCurveTax` | in | **permissionless** (pulls from caller — donation only) |
| `Dividend.deposit` | in | **permissionless** (pulls from caller — donation only) |
| `_swapTokensForQuote` / `_addLiquidity` / `_buyBackAndBurn` | in/out | internal, `amountOutMin = 0` |
| `dispatch()` → fee/market/commission receivers | out | **permissionless trigger**, fixed destinations |
| `Dividend.withdrawDividends*` / `distributeDividend` | out | **permissionless trigger**, per-holder accounting |
| `withdrawAll` / `emergencyWithdraw` | out | `onlyOwner` (= Portal) |

### Authority model

| Contract | Owner / admin | Live value |
|---|---|---|
| bBroker token | `owner()` | `0x0` — `startMigration`/`finalizeMigration` permanently dead |
| TaxProcessor clone | `owner()` | Portal (`0xe2ce…9de0`) |
| Dividend clone | `owner()` | Portal |
| Portal | `DEFAULT_ADMIN_ROLE`; proxy admin | ProxyAdmin `0xb248…9bd4`, owned by Gnosis Safe 3-of-4 |
| SPCXB (quote) | `DEFAULT_ADMIN_ROLE` / `ISSUER_ROLE`; beacon owner | EOAs — uncapped `mint()`, single-key beacon |
| SwapRegistry | proxy admin owner | bare EOA; dormant here (`converter == address(0)`) |

All three clones are initialized (`_initialized == 1` at slot 0, verified on-chain), and all three
implementations call `_disableInitializers()` in their constructors.

### Live configuration (read on-chain, block 116,127,377)

```
poolState.state                 = 2 (TaxEnforcedAntiFarmer)
buyTaxRate / sellTaxRate        = 0 bps / 100 bps
liquidationThreshold            = 400,000e18   (MIN 50,000e18, initial/ceiling 400,000e18)
balanceOf(token)  (accrued tax) = 312,159e18
pools[]                         = { mainPool } only    (no setter exists)
feeRate                         = 1000 bps (10%)
mktOrVaultBps1                  = 10000 bps
deflationBps / lpBps / dividendBps / commissionBps = 0 / 0 / 0 / 0
liqSmoothingGapQuote            = 8.9286 SPCXB
Dividend: totalShares 696,776,936e18, mdps 0, totalDividendsDistributed 0,
          minimumShareBalance 10,000e18
          excludedFromDividends[taxProcessor] = true, [Portal] = true
Pair reserves                   = 278.66 SPCXB / 96,743,304 bBroker
```

Derived: pool TVL ≈ **$64.6K**, aggregate shareholder market value ≈ **2,007 SPCXB ≈ $233K**, one
full liquidation moves ≈ **1.15 SPCXB ≈ $134**. (SPCXB priced at the $116 deploy-time anchor
hardcoded in `TaxProcessorAdminImpl._bscAssetQuotePriceUsd`.)

---

## 2. Invariants targeted

| # | Invariant | Verdict |
|---|---|---|
| I1 | `totalSupply` is constant; no path mints or destroys tokens after `initialize()` | holds |
| I2 | `initialize()` on the token / Dividend / TaxProcessor is callable exactly once, and never on the implementation | holds |
| I3 | Processor quote balance ≥ Σ tracked quote buckets at all times | holds — every credit path (`_processFeeQuote`, `_processFeeToken`, `_processTokenDistribution`) sums to *exactly* the input, with the integer-division remainder credited to `feeQuoteBalance` |
| I4 | `Σ userInfo[h].share == totalShares` | holds — every write goes through `_setShare`, which updates both sides atomically; `setShare`'s early returns write neither |
| I5 | `Σ withdrawableDividendOf(h) ≤ dividendToken.balanceOf(Dividend)` | holds — `deposit` raises `mdps` by `floor(amount·2^128/totalShares)`, so aggregate accrual ≤ amount; `_accruedFor` floors, `_debtFor` ceils |
| I6 | `share == 0 ⟹ rewardDebt == 0` (relied on by `_setShare`'s skipped SLOAD) | holds on all five zeroing paths |
| I7 | Tax can only be diverted from a transfer, never exceed it (`amount - tax` never underflows) | holds while `sellTaxRate ≤ 10000`; enforced only by the launcher, not by the token |
| I8 | Only the token can drive `processTaxTokens`; only the processor holds allowance over the token's tax balance | holds (`onlyTaxToken`; the max allowance is granted *to* the processor, so only the processor can pull, and only via the gated entrypoint) |
| I9 | No unprivileged caller can change a payout destination | holds — `feeReceiver`, `_mktOrVaultAddress1..4`, `commissionReceiver`, `dividendAddress`, `converter`, `forwardAddress` are all `onlyOwner`-set |
| I10 | Delegatecall targets are immutable and not attacker-influenceable | holds — `DISPATCH_IMPL`/`ADMIN_IMPL` are constructor immutables in shared implementation bytecode; Portal facets likewise |
| I11 | Reentrancy across the token↔processor↔AMM cycle cannot double-process or strand tax | holds — `notLiquidating` blocks token-side recursion, `_swapping` parks processor-side recursion into `deferredTaxTokenBalance`, `dispatch()` is `nonReentrant`, `reconcileToken` is self-call-only |
| I12 | Dividend payouts are settled before funds move (no claim replay) | holds — `_withdrawDividendOfUser` writes `rewardDebt`, zeroes `pendingBalance`, and bumps `withdrawnDividends` before `_sendToken` |
| I13 | A hostile ERC-20 on either side cannot inflate credited buckets beyond tokens received | holds for the swap path (balance-diff) and `Dividend.deposit` (balance-diff); **does not hold** for `processBondingCurveTax` — see sub-threshold note S4 |

Invariants I1–I12 survived. I13 has a single hole that is unreachable for this deployment's quote
token and produces no attacker gain in any case.

---

## 3. Findings

**None.**

No candidate survived falsification while also clearing the disproportionality gate. The controlling
reason is structural, not incidental: this deployment has **no pooled user capital anywhere in the
protocol's own contracts**. The token holds only in-flight tax (312,159 bBroker ≈ $90); the
TaxProcessor holds zero of every tracked bucket; the Dividend contract holds zero and has never
distributed (`mdps == 0`, `dividendBps == 0`). The only real pot in the graph is the AMM pair
itself (≈ $64.6K, 98.11% of LP burned), and the token grants no authority over it — the only lever
protocol code has on the pair is its own unprotected (`amountOutMin = 0`) swaps, whose exploitation
is a sandwich and is both out of scope and, at $134 per liquidation with 0.41% price impact,
economically negligible.

---

## 4. Coverage — material candidates considered and dismissed

**Dividend / share accounting**

- *Flash-loan share capture ahead of a permissionless `deposit`* — the canonical MasterChef attack;
  share is a spot balance and `dispatch()`/`deposit()` are both permissionless, so it is genuinely
  reachable atomically (flash-swap bBroker out of the pair at 0% buy tax, `dispatch()`, claim,
  repay). **Dismissed: no pot.** `dividendBps == 0`, `mdps == 0`, `totalDividendsDistributed == 0` —
  the protocol never deposits. Even with dividends enabled it is unprofitable: repaying the borrow
  is a transfer *to* `mainPool` and therefore pays the 1% sell tax plus 0.25% flash fee, so
  round-trip cost is ≈1.25–1.5% of notional, and profit requires a *single* pending deposit
  exceeding ~1.5% of aggregate shareholder value (~$3.5K) against ~$134 of tax processed per
  liquidation and a permissionless dispatch that keeps the queue drained.
- *`refreshShares` timing attack (register a large un-excluded balance immediately before a
  controlled deposit)* — **mitigated here**: gated to `owner`/`keepers`, and the contract's own
  natspec documents this exact rationale.
- *Pair accruing dividend shares and diluting holders* — **mitigated**: `_afterTokenTransfer` skips
  `pools[from]`/`pools[to]`; `userInfo[pair]` is `(0,0,0)` on-chain.
- *TaxProcessor accruing dividend shares on its `deferredTaxTokenBalance`* — reachable by code
  (`_afterTokenTransfer` does not skip the processor) but **mitigated by live state**:
  `excludedFromDividends[taxProcessor] == true`, so `setShare` returns early.
- *`mdps` overflow to brick `setShare` (and therefore all transfers) or to brick `deposit` inside
  `dispatch()`* — **unreachable**: `fullMulDiv`/`fullMulDivUp` carry 512-bit intermediates, so
  `share < 2^128` cannot revert; reaching a reverting `mdps` needs ≈1e60 wei of deposits at the
  `minimumShareBalance` floor, and `totalShares` (6.97e26) is not attacker-reducible.
- *`Σ share` desynchronising from `totalShares` to cause an underflow DoS on transfers* — **not
  reachable**: `excludeAddress` zeroes the share as it excludes, `unexcludeAddress` leaves it at 0,
  the deferral branch writes nothing, and `refreshShares` routes through `_setShare`.
- *Reentrancy on the WETH-unwrap payout path (`withdrawDividendsFor(user, true)`)* — **mitigated**:
  state is written before `_sendToken`, so a reentrant claim computes 0. Also inapplicable —
  `dividendToken` is SPCXB, not WETH.
- *Double-claim via `pendingBalance` + `rewardDebt`* — arithmetic verified: floor on accrual, ceil on
  debt, `pendingBalance` zeroed on payout. No path pays twice.

**TaxProcessor**

- *`dispatch()` permissionless* — **no gain**: destinations are `onlyOwner`-set storage; the caller
  chooses only *when*.
- *Self-triggered sandwich of the `amountOutMin = 0` liquidation swap* — out of scope (sandwich /
  MEV) **and** negligible: 400,000 bBroker is 0.41% of the pair's token reserve, ≈ $134 notional,
  and the attacker's own leg pays 1% sell tax + 0.25%.
- *Forcing `processTaxTokens` to revert (nested `pair.swap` inside a flash swap hits `Pancake:
  LOCKED`) so the `catch` in `FlapTaxTokenV3._processTax` dumps the token's entire tax balance to the
  processor, bypassing smoothing* — reachable and free, but **no gain**: the dumped tokens are
  swapped by `_afterReconcile → reconcileToken` and credited to the same fee/market receivers.
  Smoothing is inert here anyway (see next item), so the forced path and the normal path sell the
  same amount.
- *Manipulating `_quoteToTaxTokens` (spot `getAmountsIn`) to control `gapInTokens` and thus how much
  is dumped* — out of scope (spot-price manipulation), and **already degenerate**: at live prices
  `gapInTokens ≈ 3,210,393` ≫ `threshold = 400,000`, so `returnedToToken == 0` and every round
  processes the full amount regardless.
- *`processBondingCurveTax` permissionless* — **donation only**: it pulls quote from `msg.sender` and
  credits buckets that pay out to fixed protocol receivers.
- *Bucket over-credit / under-credit* — arithmetic verified: `_processFeeQuote`, `_processFeeToken`,
  and `_processTokenDistribution` each distribute *exactly* their input, remainder to fee.
- *`_reconcileBalance` missing `dividendTokenBalance` from `trackedBalance` while
  `dividendToken == quoteToken` (would re-distribute already-earmarked quote)* — **unreachable**:
  `dividendTokenBalance` is zeroed at the top of dispatch and any failed deposit is restored into
  `pendingDividendQuoteTokenBalance` (which *is* tracked), so it is always 0 when reconcile runs.
- *`_addLiquidity` reentrancy — a nested liquidation swapping the pair mid-`addLiquidity`, before
  `pair.mint` reads reserves* — real in the `reconcileToken` path where `notLiquidating` is still
  true, but **unreachable here**: `lpBps == 0` and `lpQuoteBalance == 0`, so `_addLiquidity` is never
  entered. Loss would land on the (98.11% burned) LP, not on the attacker's ledger.
- *Stale `safeApprove` left after a failed `deposit`* — **not exploitable**: the allowance is held by
  the Dividend contract over the processor, and `deposit` only ever pulls from `msg.sender`; no path
  makes Dividend call `transferFrom(processor, …)`.
- *`gas: maxBuyBackGasLimit` + EIP-150 63/64 griefing of the buyback* — no attacker gain, and
  `deflationBps == 0` so the branch is dead.
- *Calling `executeDispatch()` directly on `DISPATCH_IMPL`, or on the clone* — impl runs against its
  own zero storage and reverts; the clone has no such selector and no fallback.

**Token**

- *Re-initialization / implementation takeover* — **unreachable**: `_disableInitializers()` in every
  implementation constructor, `_initialized == 1` on all three clones (verified on-chain).
- *Front-running `initialize()` between clone creation and initialization to capture the 1e9 mint
  and ownership* — Portal creates and initializes atomically; `ClonesUpgradeable.clone()` is
  nonce-based CREATE, so the address is not known in advance.
- *Tax-free window during liquidation* — `_getTaxWithPoolState` returns 0 for **everyone** while
  `notLiquidating == false`. This is intentional (so the protocol's own swap is untaxed) and
  **not exploitable**: no attacker-controlled code executes inside the window. The chain is
  token → processor → router → pair → SPCXB `_update`; the router passes empty `data` to
  `pair.swap`, so no `pancakeCall` callback fires.
- *`_mint` in `initialize()` runs before `mainPool`/`pools[]` are set, registering the full 1e9 as a
  dividend share for the launcher* — real ordering defect, **neutralised** by
  `excludedFromDividends[Portal] == true`, and unreachable regardless (atomic init).
- *Tax avoidance via unregistered pools* — `pools` is populated only in `initialize()` and has **no
  setter**, so the documented "anti-farmer tax applied to all pools including V3" only ever covers
  pools known at launch; anyone can open a new V2/V3 pool and trade it untaxed. **Dismissed: profit
  proportional to stake** (the farmer must supply real liquidity) and it is a tokenomics gap, not
  value extraction.
- *`uint96`/`uint64`/`uint48` truncation in `PackedPoolState`* — all live values are far inside
  range (`threshold ≤ 4e23 ≪ 2^96`); the only truncation risks are launcher-supplied
  (`taxDuration`), not attacker-supplied.

**Portal / upstream**

- *`Portal.inspect(bytes)` is `external` and non-`view`, and `delegatecall`s with attacker-supplied
  calldata* — **mitigated**: the selector is whitelisted to a fixed set of lens/roller/tweak view
  selectors before dispatch, and delegatecall resolves on the target's own selector table, so no
  state-changing function is reachable. Flagged as a smell, not a finding.
- *Portal role/authority seizure* — all entrypoints are `onlyRole`-gated or delegate to
  role-gated facets; `initialize` is spent.
- *SPCXB uncapped `mint()`, single-EOA upgrade beacon, EOA-owned SwapRegistry proxy admin* —
  genuine and severe **custodial** risk (a single key can mint the pool's money asset without
  limit), but reachable only via privileged keys or key compromise, which the brief places out of
  scope. Worth restating to stakeholders as a trust assumption, not as an exploitable vulnerability.
- *Compliance / PauseManager* — fully role-gated; no permissionless state change. Their only
  attacker-relevant property is that a blocked/paused SPCXB reverts inside `pair.swap`, which is an
  admin-side liveness risk.
- *ERC-8056 UI multiplier on SPCXB* — display-only (`balanceOfUI`/`totalSupplyUI`); `balanceOf` is
  raw ERC-20, so SPCXB is **not** rebasing from any integrator's perspective. Multiplier updates are
  admin/issuer-gated and bounded to [1e9, 1e27].
- *OperatorWallet / BurnWallet proxy takeover via uninitialized `initialize()`* — both are
  initialized on-chain (live owner/operator non-zero).

---

## 5. Sub-threshold observations (real, but produce no attacker gain — not findings)

- **S1 — 1 wei permanently pins `magnifiedDividendPerShare` non-zero.** `Dividend.deposit()` is
  permissionless; depositing 1 wei of SPCXB sets `mdps ≈ 4.9e5`. That (a) permanently bricks
  `setDividendToken` (`require(magnifiedDividendPerShare == 0)`) and (b) permanently adds an
  `SSTORE_SET` for `rewardDebt` to every first-receive transfer — the exact ~22.1K-gas increase the
  `deferredOrigins` mechanism exists to avoid, which the contract's own natspec says can push tight
  callers into out-of-gas, and `_afterTokenTransfer` re-reverts on failure rather than degrading.
  Attacker gain: zero. Cost: 1 wei + gas.
- **S2 — `pools` has no setter.** The anti-farmer tax cannot ever be extended to pools created after
  launch, which is precisely what the feature was documented to prevent.
- **S3 — smoothing is inert at current prices.** `gapInTokens ≈ 3.21M` ≫ `threshold = 400K` makes
  `returnedToToken == 0`, so `liqSmoothingGapQuote` never actually smooths anything and every
  liquidation is a full dump. This is a parameter/price-regime mismatch, not a code defect.
- **S4 — `processBondingCurveTax` credits buckets from the requested amount, not a balance diff.**
  A fee-on-transfer quote token would let any caller credit more than the contract received, driving
  tracked buckets above the real balance and reverting the next `dispatch()`. Not reachable with
  SPCXB. Contrast with `Dividend.deposit` and `_swapTokensForQuote`, which both use balance diffs.
- **S5 — the protocol's own reconcile-path swap pays the 1% sell tax; the liquidation-path swap does
  not.** `notLiquidating` is true when `reconcileToken` runs, so 1% of every reconciled amount
  cycles back into the token contract instead of reaching the receivers.
- **S6 — `_dispatchOneWalletERC20` forwards all remaining gas to a contract wallet** (`wallet.call{value: 0}("")`)
  after the transfer and before `_reconcileBalance`. `dispatch()` is `nonReentrant`, so this is safe
  today, but it hands full control to a configured (non-attacker) address mid-dispatch.

---

## 6. Assumptions and limitations

1. **Unverified bytecode.** `ADMIN_IMPL` (`0x4eaa…c90b`) and `DISPATCH_IMPL` (`0x54f6…fdcce`) are the
   delegatecall targets for *every* admin setter, `withdrawAll`, and the whole of `dispatch()`, and
   neither has published source. This audit assumes they match `TaxProcessorAdminImpl` and
   `TaxProcessorV2DispatchImpl` in the verified `TaxProcessorUniV2` bundle. That match is
   circumstantial (same constructor signature, deployed via `new` from the constructor that stores
   them as immutables), **not** a bytecode equality proof. If either differs, every conclusion about
   dispatch accounting, bucket solvency (I3), and payout destinations (I9) must be re-derived.
2. **`marketAddress` (`0x4211…9c14`) is 500 bytes of unverified bytecode** and receives 90% of all
   tax revenue (303.26 SPCXB routed to date). Its behaviour under the zero-value ping in
   `_dispatchOneWalletERC20` was not analysable.
3. **Portal facets are out of tree.** `PORTAL_TRADE_V2`, `PORTAL_LAUNCHER*`, `PORTAL_TWEAK`,
   `PORTAL_LENS*`, `PORTAL_ROLLER`, the migrators, `CurveModule`, and `MultiDexRouter` are
   delegatecall targets referenced only by address. The bonding-curve pricing, launch, and migration
   logic — where the launchpad's pooled reserves actually live — could not be audited. Statements
   about token/Dividend/TaxProcessor *initialization atomicity* and about `sellTaxRate ≤ 10000` (I7)
   rest on launcher behaviour that was not read.
4. **SPCXB price.** The $116 figure is the deploy-time anchor hardcoded in
   `TaxProcessorAdminImpl._bscAssetQuotePriceUsd`, not a live quote. All USD magnitudes scale
   linearly with it; none of the dismissals flip unless SPCXB is mispriced by more than ~25×.
5. **Token behaviour assumed.** SPCXB is assumed non-fee-on-transfer, non-reentrant, and
   revert-on-failure — confirmed by reading `SecuritiesToken` / `ERC8056BaseUpgradeable`, whose
   `balanceOf` is raw and whose `_update` only adds pause/compliance checks. If SPCXB were ever
   upgraded (single-EOA beacon) to take a transfer fee, S4 becomes live and the processor's tracked
   buckets desynchronise from its balance.
6. **State is a single snapshot.** Live values were read at block ~116,127,377. `dividendBps == 0`,
   `deflationBps == 0`, and `lpBps == 0` are the load-bearing facts behind several dismissals, and
   Portal (as owner) can change all three via `setTaxConfig`. If dividends are ever enabled, the
   flash-loan share-capture candidate should be re-evaluated against the pot size at that time; if
   `lpBps` is ever enabled, the `_addLiquidity` reentrancy in the `reconcileToken` path becomes
   reachable.

---

## 7. Calibration

Severity was not assigned because nothing was reported. The gate applied, in order:

- **Disproportionality** — every surviving candidate either had a bounded pot smaller than the
  attacker's own round-trip cost (≥1.25% of notional, forced by the 1% sell tax on any repayment
  into `mainPool`), or produced zero attacker gain at all (griefing, dilution toward fixed protocol
  receivers).
- **Reachability** — several candidates were reachable but pointed at pots that are empty on-chain
  (`dividendBps == 0`, all six quote buckets at 0, `mdps == 0`). Dismissals that depend on live
  configuration rather than on code are labelled as such above, so they can be re-tested if Portal
  changes the config.
- **Scope** — the two highest-severity issues in the graph are the SPCXB uncapped mint behind three
  EOAs plus a single-key upgrade beacon, and the unverified `ADMIN_IMPL`/`DISPATCH_IMPL`. Both are
  custody/trust problems reachable only through privileged keys, which the brief excludes. They are
  recorded here because they dominate the real risk profile of this deployment even though they are
  not unprivileged-attacker vulnerabilities.

Reporting zero findings here is a statement about this deployment's structure — a fixed-supply token
with no pooled user capital, fixed payout destinations, and its only real value sitting in a
third-party AMM pair the protocol has no authority over — not a statement that the code is free of
defects. Section 5 lists the defects that exist.
