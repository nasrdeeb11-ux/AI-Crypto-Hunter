"""Paper-only adaptive profit target and compounding allocation rules.

Targets are scenario settings, not guaranteed returns. This module never places orders.
"""
from dataclasses import dataclass


MIN_TARGET_PCT = 3.0
MID_TARGET_PCT = 4.0
MAX_TARGET_PCT = 5.0


def select_profit_target(score, signal):
    """Choose a 3-5% gross target from the existing scanner score."""
    if signal != "شراء محتمل":
        return None
    score = float(score)
    if score >= 85:
        return MAX_TARGET_PCT
    if score >= 70:
        return MID_TARGET_PCT
    if score >= 55:
        return MIN_TARGET_PCT
    return None


@dataclass(frozen=True)
class ProfitAllocation:
    stake: float
    realized_net_profit: float
    reinvested: float
    wallet_reserve: float
    next_stake: float
    paused: bool


def allocate_realized_result(stake, realized_net_profit):
    """Split actual net profit 50/50; pause after any non-profitable result.

    Fees and slippage must already be deducted from realized_net_profit.
    The reserved wallet balance is never added back to trading stake.
    """
    stake = float(stake)
    profit = float(realized_net_profit)
    if stake <= 0:
        raise ValueError("stake must be positive")
    if profit <= 0:
        return ProfitAllocation(
            stake=stake,
            realized_net_profit=profit,
            reinvested=0.0,
            wallet_reserve=0.0,
            next_stake=stake,
            paused=True,
        )
    reinvested = round(profit * 0.5, 8)
    reserve = round(profit - reinvested, 8)
    return ProfitAllocation(
        stake=stake,
        realized_net_profit=profit,
        reinvested=reinvested,
        wallet_reserve=reserve,
        next_stake=round(stake + reinvested, 8),
        paused=False,
    )


def plan_paper_target(stake, score, signal):
    """Return target amount and 50/50 hypothetical split for display/testing."""
    target_pct = select_profit_target(score, signal)
    if target_pct is None:
        return None
    gross_profit = float(stake) * target_pct / 100.0
    return {
        "target_pct": target_pct,
        "gross_profit": gross_profit,
        "reinvested": gross_profit * 0.5,
        "wallet_reserve": gross_profit * 0.5,
        "next_stake_if_target_hit": float(stake) + gross_profit * 0.5,
    }


@dataclass(frozen=True)
class ManualWithdrawal:
    trading_balance: float
    wallet_balance: float
    withdrawn: float


def withdraw_to_wallet(trading_balance, wallet_balance, amount, locked_amount=0.0):
    """Move funds to the reserved wallet without pausing paper trading.

    This updates ledger balances only; it does not change the trading engine
    running state, open positions, or next-stake calculation. Funds locked in
    open paper positions cannot be withdrawn.
    """
    trading = float(trading_balance)
    wallet = float(wallet_balance)
    amount = float(amount)
    locked = float(locked_amount)
    if trading < 0 or wallet < 0 or locked < 0:
        raise ValueError("balances and locked amount cannot be negative")
    available = round(trading - locked, 8)
    if amount <= 0:
        raise ValueError("withdrawal amount must be positive")
    if amount > available + 1e-8:
        raise ValueError("withdrawal exceeds available trading balance")
    return ManualWithdrawal(
        trading_balance=round(trading - amount, 8),
        wallet_balance=round(wallet + amount, 8),
        withdrawn=round(amount, 8),
    )
