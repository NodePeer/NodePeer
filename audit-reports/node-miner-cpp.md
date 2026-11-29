# Review: `node/miner.cpp` (Peercoin stake minter)

No outright showstopper found, but there are two real bugs in the minter loop
and one possible consensus-level problem to check.

> Scope: review by reading only. The code was not compiled, and the rest of
> the tree was not available.

## Likely bugs

### 1. Stale `pindexPrev` in `mint_once`

The tip is read under `cs_main` for the sync check, the lock is dropped, and
`CreateNewBlock` then re-reads the tip under a new lock.
`IncrementExtraNonce(pblock, pindexPrev, ...)` then rewrites the coinbase
height from the old pointer.

If a block arrives in that window, the block is built on the new tip with the
old height. `ProcessBlockFound`'s stale check passes, so a found stake is
thrown away on the height check.

**Fix:** read `ActiveChain().Tip()` inside the same `LOCK2` scope as
`CreateNewBlock`, or look it up from `pblock->hashPrevBlock`.

### 2. Exception handling contradicts the retry design

`PoSMiner`'s outer `catch (const std::runtime_error&)` logs and returns, so
`ThreadStakeMinter` sees a normal exit and stops minting permanently. Only
non-`runtime_error` exceptions reach the "back off and retry" path.

**Fix:** either let the exception propagate or drop the retry loop.

### 3. `ApplyArgsManOptions` ignores its `args` parameter

It reads `gArgs` instead. This is harmless today but wrong for any caller
passing a different `ArgsManager`.

## Check against consensus rules

### Mempool timestamp bound for PoS blocks

`addPackageTxs` is passed `pblock->nTime`, which is the current time, not the
coinstake time. The header code sets `nTime` to the coinstake time and then
immediately overwrites it with `GetMaxTransactionTime()`.

If consensus requires block time to equal coinstake time, a mempool
transaction newer than the coinstake makes `TestBlockValidity` throw and
wastes the stake. The `nTime &&` test in `TestPackageTransactions` suggests
the intended argument was the coinstake time for PoS and 0 for PoW.

## Minter robustness

- **Setup runs too early and only once per wallet.** The UTXO count behind
  `pos_timio` is taken before the locked, peer and sync checks, so it can be
  computed mid-sync and is never refreshed.
- **`-staketimio` may have been dropped.** The 500 ms base is hardcoded;
  upstream is believed to read it from `-staketimio`, so check whether that
  was intentional.
- **Only `wallets.front()` is ever used.** If it is watch-only or blank,
  `GetNewDestination` fails every 10 seconds with a misleading "Keypool ran
  out" log, and other wallets are never tried.
- **Stale warnings.** After an unlock, the "locked wallet" warning stays up
  while the no-peers/IBD branch keeps returning early. The `stop_minter` path
  leaves "Minting suspended" showing although the thread has exited for good.
- **Unreachable branch.** With the wallet enabled, `CreateNewBlock` returns
  null only when `fPoSCancel` is true, so the "Keypool ran out" branch after
  it is dead and its message is wrong.
- **Dead boost code.** `catch (::boost::thread_interrupted)` can never fire
  now that the thread is a `std::thread`; the `<boost/thread.hpp>` include can
  go too.

## Lifetime and shutdown

- **`m_minter_thread`** is a non-static global with a member-style name.
  Calling `MintStake` twice assigns to a joinable thread and calls
  `std::terminate`.
- **Join order.** The thread holds a raw `connman` pointer and uses
  `chainman`, `mempool` and `wallet_loader`. Confirm `Shutdown()` joins it
  before any of those are reset.
- **No null checks.** `m_node.connman` is dereferenced unchecked in both
  `PoSMiner` and `ThreadStakeMinter`. `CreateNewBlock` dereferences
  `pfPoSCancel` and `m_node` unchecked whenever `pwallet` is set.
- **`nLastCoinStakeSearchInterval`** is a plain `int64_t` written by the
  minter; if RPC reads it, that is a data race. Make it `std::atomic`.

## Build and cleanup

- **The `ENABLE_WALLET` guards don't work.** Wallet headers and
  `using wallet::...` are unconditional, so a no-wallet build fails anyway.
- **Includes.** `rpc/blockchain.h`, `validation.h` and `wallet/wallet.h` are
  included twice, and `<cmath>` is missing for `sqrt`.
- **Dead or unused code.** The null check after `new CBlockTemplate()` can
  never fire, and `ProcessBlockFound` never uses `chainparams`.
- **Misleading log.** `ProcessBlockFound` logs `vtx[0]->vout[0].nValue` as
  "generated", which is always 0 for PoS blocks.

## What looks sound

The wallet handling in `mint_once` itself: the `shared_ptr` is declared first
so it is released after the locks, the `weak_ptr` detects a wallet change, and
every path goes through the interruptible sleep.

## Time of audit

Audit performed after: https://github.com/NodePeer/NodePeer/commit/85d2fc3f855bb31a450fbe4802ae26fb08793fc5
