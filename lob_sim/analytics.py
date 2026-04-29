from __future__ import annotations

from collections.abc import Sequence

from lob_sim.models import BookLevel, Side, Trade


def book_metrics(
    bids: Sequence[BookLevel],
    asks: Sequence[BookLevel],
    last_trade: Trade | None = None,
) -> dict:
    best_bid = bids[0].price if bids else None
    best_ask = asks[0].price if asks else None
    top_bid_qty = bids[0].quantity if bids else 0
    top_ask_qty = asks[0].quantity if asks else 0
    total_bid_qty = sum(level.quantity for level in bids)
    total_ask_qty = sum(level.quantity for level in asks)
    total_qty = total_bid_qty + total_ask_qty

    mid = None
    spread = None
    microprice = None
    if best_bid is not None and best_ask is not None:
        mid = round((best_bid + best_ask) / 2, 4)
        spread = round(best_ask - best_bid, 4)
        top_total = top_bid_qty + top_ask_qty
        if top_total:
            microprice = round(
                (best_ask * top_bid_qty + best_bid * top_ask_qty) / top_total,
                4,
            )

    imbalance = 0.0
    if total_qty:
        imbalance = round((total_bid_qty - total_ask_qty) / total_qty, 4)

    return {
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid": mid,
        "spread": spread,
        "microprice": microprice,
        "imbalance": imbalance,
        "top_bid_qty": top_bid_qty,
        "top_ask_qty": top_ask_qty,
        "total_bid_qty": total_bid_qty,
        "total_ask_qty": total_ask_qty,
        "last_trade_price": last_trade.price if last_trade else None,
        "last_trade_qty": last_trade.quantity if last_trade else None,
    }


def vwap(trades: Sequence[Trade]) -> float | None:
    total_qty = sum(trade.quantity for trade in trades)
    if not total_qty:
        return None
    notional = sum(trade.notional for trade in trades)
    return round(notional / total_qty, 4)


def estimate_market_impact(
    side: Side | str,
    quantity: int,
    bids: Sequence[BookLevel],
    asks: Sequence[BookLevel],
    mid: float | None = None,
) -> dict:
    side = Side.parse(side)
    remaining = int(quantity)
    if remaining <= 0:
        raise ValueError("quantity must be positive")

    levels = asks if side is Side.BUY else bids
    filled = 0
    notional = 0.0
    touched_levels = 0

    for level in levels:
        if remaining <= 0:
            break
        fill_qty = min(remaining, level.quantity)
        filled += fill_qty
        notional += fill_qty * level.price
        remaining -= fill_qty
        touched_levels += 1

    average_price = round(notional / filled, 4) if filled else None
    slippage_bps = None
    if average_price is not None and mid:
        direction = 1 if side is Side.BUY else -1
        slippage_bps = round(direction * (average_price - mid) / mid * 10_000, 2)

    return {
        "side": side.value,
        "requested_quantity": quantity,
        "filled_quantity": filled,
        "unfilled_quantity": remaining,
        "average_price": average_price,
        "notional": round(notional, 2),
        "levels_touched": touched_levels,
        "slippage_bps": slippage_bps,
    }

