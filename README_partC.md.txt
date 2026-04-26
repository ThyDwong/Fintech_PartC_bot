
## 1. Kiến trúc hệ thống

```
┌─────────────────────────────────────────────────────────────────┐
│                  Arbitrage Paper Bot v3.5                       │
│                                                                 │
│  ┌──────────────────────┐    ┌──────────────────────┐           │
│  │  Module 1            │    │  Module 2            │           │
│  │  Market Data         │───▶│  Spread Engine       │           │
│  │  Ingestion           │    │  (Real-time)         │           │
│  │  Bitget + MEXC API   │    │  Gross / Net spread  │           │
│  └──────────────────────┘    └──────────┬───────────┘           │
│                                         │                       │
│                          ┌──────────────▼───────────┐           │
│                          │  Module 3                │           │
│                          │  Order Logger            │           │
│                          │  (Paper only — no order) │           │
│                          └──────────────┬───────────┘           │
│                                         │                       │
│                          ┌──────────────▼───────────┐           │
│                          │  Module 4                │           │
│                          │  Latency & Profit        │           │
│                          │  Analysis + Dashboard    │           │
│                          └──────────────────────────┘           │
└─────────────────────────────────────────────────────────────────┘
```

Luồng dữ liệu:

```
Bitget REST API ──┐
                  ├──▶ Spread Calc ──▶ Threshold Check ──▶ CSV Logger ──▶ Dashboard
MEXC REST API  ───┘
```

Bot polling theo chu kỳ `0.5 giây / lần` (có thể cấu hình), theo dõi **10 cặp** đồng thời.


## 2. Mô tả từng module

### Module 1 — Market Data Ingestion

File: `partC_arbitrage_paper_bot_v3.py` — hàm `get_bitget_ticker()`, `get_mexc_ticker()`

Nhiệm vụ: Lấy best bid / ask từ 2 sàn qua Public REST API, không cần API key.

| Sàn    | Endpoint                                       |
|-----   |----------                                      |
| Bitget | `GET /api/v2/mix/market/ticker` (USDT-FUTURES) |
| MEXC   | `GET /api/v1/contract/ticker`                  |

- Tự động retry 2 lần nếu request thất bại (`HTTP_RETRY = 2`).
- Timeout mỗi request: 8 giây (`HTTP_TIMEOUT = 8`).
- Ghi `receive_ts_ms` (Unix ms) ngay khi nhận dữ liệu để đo latency chính xác.
- Xử lý nhiều dạng field name khác nhau của từng sàn (`bidPr`, `bestBid`, `bid`, `bidPrice`, ...).

10 cặp theo dõi:

```
BTC/USDT  ETH/USDT  SOL/USDT  DOGE/USDT  XRP/USDT
PEPE/USDT  SHIB/USDT  LINK/USDT  SUI/USDT  NVD_A/USDT
```

### Module 2 — Real-time Spread Engine

File: `partC_arbitrage_paper_bot_v3.py` — hàm `calc_spread_pct()`, `evaluate_direction()`

Nhiệm vụ: Tính spread và đánh giá hướng arbitrage cho cả 2 chiều.

Công thức:

```
Spread Gross (%) = (bid_sell − ask_buy) / ask_buy × 100

Spread Net   (%) = Spread Gross − Fee_est (%)
                 = Spread Gross − 0.08%

Profit lý thuyết (USDT) = Notional × Spread_Net / 100
```

- Đánh giá đồng thời **2 chiều**: `Bitget→MEXC` và `MEXC→Bitget`.
- Chọn chiều có spread net cao hơn để hiển thị.
- Ngưỡng kích hoạt mặc định: `Spread_Net > 0.20%`.
- `Notional` mô phỏng tối đa `100 USDT` (lấy min của size available hai sàn).


### Module 3 — Order Logger (Paper Trading)

File: `partC_arbitrage_paper_bot_v3.py` — hàm `write_opportunity()`, `write_snapshot()`, `write_no_opportunity_latency()`

Nhiệm vụ: Không đặt lệnh thật. Chỉ ghi lại cơ hội và trạng thái thị trường vào CSV.

Ghi `partC_opportunity_log.csv` khi `Spread_Net > SPREAD_NET_THRESHOLD_PCT`:

| Cột                       | Mô tả                                        |
|-----                      |-------                                       |
| `timestamp_detected`      | Thời điểm phát hiện cơ hội (ISO 8601, GMT+7) |
| `pair`                    | Cặp giao dịch                                |
| `exchange_buy`            | Sàn mua (ask thấp hơn)                       |
| `price_ask`               | Giá ask tại sàn mua                          |
| `size_available_buy`      | Khối lượng ask khả dụng                      |
| `exchange_sell`           | Sàn bán (bid cao hơn)                        |
| `price_bid`               | Giá bid tại sàn bán                          |
| `size_available_sell`     | Khối lượng bid khả dụng                      |
| `spread_pct_gross`        | Spread gộp (%)                               |
| `fee_est_pct`             | Phí ước tính (%)                             |
| `spread_pct_net`          | Spread ròng (%)                              |
| `notional_simulated_usdt` | Vốn mô phỏng (USDT)                          |
| `profit_theoretical_usdt` | Lợi nhuận lý thuyết (USDT)                   |
| `latency_ms`              | Độ trễ từ nhận data đến ghi log (ms)         |

Ghi `partC_snapshot_log.csv` mỗi chu kỳ (kể cả khi không có cơ hội) — lưu toàn bộ bid/ask cả 2 sàn và trạng thái `OPPORTUNITY` / `NO_OPPORTUNITY`.

### Module 4 — Latency & Profit Analysis

File: `partC_arbitrage_paper_bot_v3.py` — hàm `_write_latency()`, `lat_stats()`, `print_dashboard()`, `print_summary()`

Nhiệm vụ: Đo latency theo 3 mốc timestamp, tính p50/p95/p99, hiển thị dashboard real-time.

3 mốc đo latency:

```
receive_ts  ──▶  detected_ts  ──▶  log_ts
     │                │                │
     └── latency_detect_ms ────────────┘
                       └── latency_log_ms ─┘
     └────────────── latency_total_ms ─────┘
```

Ghi vào `partC_latency_log.csv` cho mọi event (cả khi không có cơ hội).

Dashboard terminal real-time hiển thị:
- Bảng bid/ask, spread gross/net, hướng arbitrage cho 10 cặp.
- Tổng số cơ hội, tổng lợi nhuận lý thuyết.
- Latency mean / p50 / p95 / p99 live.
- Uptime và số cycle đã chạy.

Khi dừng (`Ctrl+C`) in Final Summary với đầy đủ thống kê.

## 3. Cài đặt

Yêu cầu: Python 3.8+

```bash
pip install requests
```
Không cần API key, không cần tài khoản sàn.

## 4. Cách chạy

```bash
py partC_arbitrage_paper_bot_v3.py
```
Hoặc:

```bash
python partC_arbitrage_paper_bot_v3.py
```
Nhấn `Ctrl+C` để dừng — bot sẽ in Final Summary trước khi thoát.

## 5. Cấu hình tham số

Chỉnh trong phần `CONFIG` đầu file:

| Tham số                       | Mặc định | Mô tả                                |
|---------                      |----------|-------                               |
| `SPREAD_NET_THRESHOLD_PCT`    | `0.20`   | Ngưỡng spread ròng để ghi cơ hội (%) |
| `FEE_EST_PCT`                 | `0.08`   | Phí taker ước tính hai chiều (%)     |
| `POLL_INTERVAL_SECONDS`       | `0.5`    | Chu kỳ polling (giây)                |
| `MAX_NOTIONAL_SIMULATED_USDT` | `100.0`  | Vốn mô phỏng tối đa mỗi lệnh (USDT)  |
| `HTTP_TIMEOUT`                | `8`      | Timeout mỗi HTTP request (giây)      |
| `HTTP_RETRY`                  | `2`      | Số lần retry khi lỗi                 |

> Lưu ý test: Nếu chạy lâu không có cơ hội, giảm `SPREAD_NET_THRESHOLD_PCT = 0.05` để kiểm tra luồng ghi log. Khi chạy chính thức dùng ngưỡng `0.20%` như đã giải trình trong báo cáo.


## 6. Output & File log

| File                        | Mô tả                                                 |
|------                       |-------                                                |
| `partC_opportunity_log.csv` | Các cơ hội arbitrage vượt ngưỡng (minh chứng cốt lõi) |
| `partC_latency_log.csv`     | Latency 3 mốc timestamp cho mọi event                 |
| `partC_snapshot_log.csv`    | Snapshot bid/ask toàn bộ 10 cặp mỗi chu kỳ            |

Các file CSV được tạo tự động khi chạy lần đầu. Chạy lại sẽ append vào file cũ (không ghi đè).

