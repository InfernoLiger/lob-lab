# LOB Lab

LOB Lab is a real-time limit order book simulator built for quant trading and SWE resumes. It implements a price-time-priority matching engine, a stochastic market-flow simulator, a browser dashboard, and a minimal WebSocket server using only Python's standard library.

I picked the order book idea because it has the best overlap between quant and software engineering:

- Quant signal: market microstructure, bid/ask spread, imbalance, microprice, slippage, market impact.
- SWE signal: low-latency data structures, event streaming, async networking, testable domain logic, browser visualization.
- Demo signal: you can run it locally and show a live book, trades, and impact estimates in seconds.

## Run

```bash
python3 -m lob_sim.ws_server
```

Then open:

```text
http://127.0.0.1:8000
```

## Test

```bash
python3 -m unittest discover -s tests -v
```

## What It Does

- Accepts limit orders, market orders, and cancellations.
- Matches orders using price-time priority.
- Handles partial fills and resting liquidity.
- Streams snapshots over a WebSocket at `/ws/book`.
- Shows live depth, spread, mid price, microprice, imbalance, trades, and impact estimates.
- Provides deterministic simulations via seeded random flow.

## Project Structure

```text
lob_sim/
  analytics.py      # spread, mid, microprice, imbalance, slippage
  engine.py         # matching engine and book state
  models.py         # order, trade, snapshot data models
  simulator.py      # stochastic market flow generator
  ws_server.py      # stdlib HTTP + WebSocket demo server
frontend/
  index.html
  app.js
  styles.css
tests/
  test_engine.py
```

## Resume Bullets

- Built a Python limit order book simulator with price-time-priority matching, partial fills, market/limit orders, cancellation, and deterministic replay tests.
- Implemented an asyncio WebSocket server from the protocol handshake/frame layer using Python standard library primitives, streaming live market-depth snapshots to a browser UI.
- Developed real-time market microstructure analytics including spread, mid price, order-book imbalance, microprice, VWAP, and market-impact/slippage estimates.

## Good Next Extensions

- Add a Redis pub/sub adapter so the matching engine, simulator, and UI gateway can run as separate services.
- Persist event logs to Parquet or SQLite for replay and strategy backtesting.
- Add latency histograms and throughput benchmarks for the matching engine.
- Implement iceberg orders, stop orders, and auction-open/close mechanics.

