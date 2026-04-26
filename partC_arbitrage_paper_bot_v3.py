"""
PART C - Cross-Exchange Arbitrage Paper Trading Bot  v3.5
Bitget vs MEXC · Public API only · No API key · No real orders

██████████████████████████████████████████████████████████
  🚀  ARBITRAGE MONITOR  –  Đẹp hơn ảnh mẫu  v3.5
██████████████████████████████████████████████████████████

Run:
    pip install requests
    py partC_arbitrage_paper_bot_v3.py

Logs:
    partC_opportunity_log.csv
    partC_latency_log.csv
    partC_snapshot_log.csv
"""

import csv
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from statistics import mean
import requests

# ─── CONFIG ─────────────────────────────────────────────────────────────────────
PAIRS = [
    "BTC_USDT", "ETH_USDT", "SOL_USDT",
    "DOGE_USDT", "XRP_USDT",
    "PEPE_USDT", "SHIB_USDT", "LINK_USDT",
    "SUI_USDT",  "NVD_AUSDT",
]

POLL_INTERVAL_SECONDS       = 0.5
FEE_EST_PCT                 = 0.08
SPREAD_NET_THRESHOLD_PCT    = 0.20
MAX_NOTIONAL_SIMULATED_USDT = 100.0

BITGET_BASE = "https://api.bitget.com"
MEXC_BASE   = "https://contract.mexc.com"

OPPORTUNITY_LOG_FILE = "partC_opportunity_log.csv"
LATENCY_LOG_FILE     = "partC_latency_log.csv"
SNAPSHOT_LOG_FILE    = "partC_snapshot_log.csv"

HTTP_TIMEOUT = 8
HTTP_RETRY   = 2

# ─── ANSI PALETTE (Cyberpunk Dark) ──────────────────────────────────────────────
RESET   = "\033[0m"
BOLD    = "\033[1m"
DIM     = "\033[2m"
ITALIC  = "\033[3m"
BLINK   = "\033[5m"

# Foreground colours
FG_GOLD   = "\033[38;5;220m"   # bright gold  – BTC
FG_AQUA   = "\033[38;5;51m"    # electric aqua – ETH / headers
FG_PINK   = "\033[38;5;213m"   # neon pink     – SOL / opportunity col
FG_LIME   = "\033[38;5;118m"   # neon lime     – positive spread
FG_RED    = "\033[38;5;196m"   # hot red       – negative spread
FG_AMBER  = "\033[38;5;214m"   # orange amber  – near-zero spread
FG_CYAN   = "\033[38;5;123m"   # bright cyan   – direction
FG_WHITE  = "\033[38;5;255m"   # pure white
FG_GRAY   = "\033[38;5;244m"   # mid gray      – dim info
FG_SILVER = "\033[38;5;250m"   # silver
FG_VIOLET = "\033[38;5;141m"   # soft violet
FG_TEAL   = "\033[38;5;43m"    # teal
FG_MINT   = "\033[38;5;121m"   # mint green

# Background colours
BG_VOID   = "\033[48;5;232m"   # near-black void
BG_DEEP   = "\033[48;5;234m"   # deep charcoal
BG_ROW_A  = "\033[48;5;235m"   # row even
BG_ROW_B  = "\033[48;5;237m"   # row odd
BG_HEAD   = "\033[48;5;17m"    # navy blue header
BG_BANNER = "\033[48;5;18m"    # deep blue banner
BG_FOOTER = "\033[48;5;233m"   # footer black
BG_OPP    = "\033[48;5;22m"    # green tint for opportunity rows

# Per-pair accent colours
PAIR_COLORS = {
    "BTC_USDT":  FG_GOLD,
    "ETH_USDT":  FG_AQUA,
    "SOL_USDT":  FG_PINK,
    "DOGE_USDT": FG_LIME,
    "XRP_USDT":  FG_CYAN,
    "PEPE_USDT": FG_VIOLET,
    "SHIB_USDT": FG_AMBER,
    "LINK_USDT": FG_TEAL,
    "SUI_USDT":  FG_MINT,
    "NVD_AUSDT": FG_SILVER,
}

# Column widths
C_PAIR   = 10
C_PRICE  = 14
C_SPREAD = 13
C_DIR    = 28
C_OPP    = 9
C_CNT    = 6

# ─── HELPERS ────────────────────────────────────────────────────────────────────
def get_terminal_width():
    try:
        return os.get_terminal_size().columns
    except Exception:
        return 140

def now_iso_ms_vn():
    vn = datetime.now(timezone.utc) + timedelta(hours=7)
    return vn.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "+07:00"

def now_time_vn():
    vn = datetime.now(timezone.utc) + timedelta(hours=7)
    return vn.strftime("%H:%M:%S %d/%m/%Y")

def now_ms():
    return int(time.time() * 1000)

def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")

def safe_float(x, default=0.0):
    try:
        return float(x) if x is not None else default
    except Exception:
        return default

def http_get_json(url, params=None):
    headers = {
        "User-Agent": "Mozilla/5.0 PartC-ArbitrageBot/3.5",
        "Accept": "application/json",
        "Connection": "close",
    }
    last_error = None
    for _ in range(HTTP_RETRY):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=HTTP_TIMEOUT)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_error = e
            time.sleep(0.2)
    raise RuntimeError(f"HTTP failed: {url} → {last_error}")

# ─── CSV SETUP ──────────────────────────────────────────────────────────────────
def ensure_csv_files():
    if not os.path.exists(OPPORTUNITY_LOG_FILE):
        with open(OPPORTUNITY_LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow([
                "timestamp_detected", "pair",
                "exchange_buy", "price_ask", "size_available_buy",
                "exchange_sell", "price_bid", "size_available_sell",
                "spread_pct_gross", "fee_est_pct", "spread_pct_net",
                "notional_simulated_usdt", "profit_theoretical_usdt", "latency_ms",
            ])

    if not os.path.exists(LATENCY_LOG_FILE):
        with open(LATENCY_LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow([
                "receive_ts", "detected_ts", "log_ts",
                "latency_detect_ms", "latency_log_ms", "latency_total_ms",
                "pair", "exchange",
            ])

    if not os.path.exists(SNAPSHOT_LOG_FILE):
        with open(SNAPSHOT_LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow([
                "timestamp_vn", "pair",
                "bitget_bid", "bitget_ask", "bitget_bid_size", "bitget_ask_size",
                "mexc_bid",   "mexc_ask",   "mexc_bid_size",   "mexc_ask_size",
                "spread_bg_to_mexc_net_pct", "spread_mexc_to_bg_net_pct", "status",
            ])

# ─── EXCHANGE FETCHERS ──────────────────────────────────────────────────────────
def get_bitget_ticker(pair):
    url = BITGET_BASE + "/api/v2/mix/market/ticker"
    params = {"symbol": pair.replace("_", ""), "productType": "USDT-FUTURES"}
    raw  = http_get_json(url, params)
    data = raw.get("data", {})
    if isinstance(data, list) and data:
        data = data[0]

    bid = safe_float(data.get("bidPr") or data.get("bestBid") or data.get("bid") or data.get("bidPrice"))
    ask = safe_float(data.get("askPr") or data.get("bestAsk") or data.get("ask") or data.get("askPrice"))
    if bid <= 0 or ask <= 0:
        raise RuntimeError(f"Bitget: bid/ask không hợp lệ cho {pair}")

    return {
        "exchange": "Bitget", "pair": pair,
        "bid": bid, "ask": ask,
        "bid_size": safe_float(data.get("bidSz") or data.get("bidSize")),
        "ask_size": safe_float(data.get("askSz") or data.get("askSize")),
        "receive_ts_ms": now_ms(),
    }

def get_mexc_ticker(pair):
    url    = MEXC_BASE + "/api/v1/contract/ticker"
    params = {"symbol": pair}
    raw    = http_get_json(url, params)
    data   = raw.get("data", {})
    if isinstance(data, list):
        data = next((x for x in data if x.get("symbol") == pair), data[0] if data else {})

    bid = safe_float(data.get("bid1") or data.get("bidPrice") or data.get("bestBid"))
    ask = safe_float(data.get("ask1") or data.get("askPrice") or data.get("bestAsk"))
    if bid <= 0 or ask <= 0:
        raise RuntimeError(f"MEXC: bid/ask không hợp lệ cho {pair}")

    return {
        "exchange": "MEXC", "pair": pair,
        "bid": bid, "ask": ask,
        "bid_size": safe_float(data.get("bid1Vol") or data.get("bidSize")),
        "ask_size": safe_float(data.get("ask1Vol") or data.get("askSize")),
        "receive_ts_ms": now_ms(),
    }

# ─── SPREAD CALC ────────────────────────────────────────────────────────────────
def calc_spread_pct(bid_sell, ask_buy):
    if ask_buy <= 0: return 0.0
    return ((bid_sell - ask_buy) / ask_buy) * 100.0

def calc_notional(ask_buy, size_buy, size_sell):
    avail = min(size_buy, size_sell) if size_buy > 0 and size_sell > 0 else 0
    return min(MAX_NOTIONAL_SIMULATED_USDT, avail * ask_buy) if avail > 0 else MAX_NOTIONAL_SIMULATED_USDT

def evaluate_direction(pair, buy_ticker, sell_ticker):
    ask_buy      = buy_ticker["ask"]
    bid_sell     = sell_ticker["bid"]
    spread_gross = calc_spread_pct(bid_sell, ask_buy)
    spread_net   = spread_gross - FEE_EST_PCT
    notional     = calc_notional(ask_buy, buy_ticker["ask_size"], sell_ticker["bid_size"])
    detected_ts  = now_ms()
    receive_ts   = max(buy_ticker["receive_ts_ms"], sell_ticker["receive_ts_ms"])
    return {
        "timestamp_detected":    now_iso_ms_vn(),
        "pair":                  pair,
        "exchange_buy":          buy_ticker["exchange"],
        "price_ask":             ask_buy,
        "size_available_buy":    buy_ticker["ask_size"],
        "exchange_sell":         sell_ticker["exchange"],
        "price_bid":             bid_sell,
        "size_available_sell":   sell_ticker["bid_size"],
        "spread_pct_gross":      spread_gross,
        "fee_est_pct":           FEE_EST_PCT,
        "spread_pct_net":        spread_net,
        "notional_simulated_usdt": notional,
        "profit_theoretical_usdt": notional * spread_net / 100.0,
        "ws_receive_ts_ms":      receive_ts,
        "opportunity_detected_ts_ms": detected_ts,
    }

# ─── CSV WRITERS ────────────────────────────────────────────────────────────────
def write_opportunity(row):
    log_ts     = now_ms()
    latency_ms = log_ts - row["ws_receive_ts_ms"]
    with open(OPPORTUNITY_LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow([
            row["timestamp_detected"], row["pair"],
            row["exchange_buy"],  round(row["price_ask"],          8), round(row["size_available_buy"],  8),
            row["exchange_sell"], round(row["price_bid"],          8), round(row["size_available_sell"], 8),
            round(row["spread_pct_gross"], 6), round(row["fee_est_pct"], 6), round(row["spread_pct_net"], 6),
            round(row["notional_simulated_usdt"], 6), round(row["profit_theoretical_usdt"], 6), latency_ms,
        ])
    _write_latency(row["pair"], row["exchange_buy"],
                   row["ws_receive_ts_ms"], row["opportunity_detected_ts_ms"], log_ts)

def write_no_opportunity_latency(pair, exchange, receive_ts, detected_ts):
    _write_latency(pair, exchange, receive_ts, detected_ts, now_ms())

def _write_latency(pair, exchange, receive_ts, detected_ts, log_ts):
    with open(LATENCY_LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow([
            receive_ts, detected_ts, log_ts,
            detected_ts - receive_ts,
            log_ts - detected_ts,
            log_ts - receive_ts,
            pair, exchange,
        ])

def write_snapshot(pair, bitget, mexc, net1, net2, status):
    with open(SNAPSHOT_LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow([
            now_iso_ms_vn(), pair,
            round(bitget["bid"], 8), round(bitget["ask"], 8),
            round(bitget["bid_size"], 8), round(bitget["ask_size"], 8),
            round(mexc["bid"],   8), round(mexc["ask"],   8),
            round(mexc["bid_size"],   8), round(mexc["ask_size"],   8),
            round(net1, 6), round(net2, 6), status,
        ])

# ─── LATENCY RING BUFFER ────────────────────────────────────────────────────────
_lat = []

def update_latency(ms):
    _lat.append(ms)
    if len(_lat) > 2000:
        _lat.pop(0)

def lat_stats():
    if not _lat:
        return {"mean": 0, "p50": 0, "p95": 0, "p99": 0, "n": 0}
    s = sorted(_lat)
    n = len(s)
    p = lambda q: s[int((n - 1) * q)]
    return {"mean": round(mean(s)), "p50": round(p(.50)),
            "p95": round(p(.95)), "p99": round(p(.99)), "n": n}

# ─── DASHBOARD RENDERER ─────────────────────────────────────────────────────────
def _pad(text, width, align="<"):
    """Pad plain text to width (ignores ANSI codes for alignment)."""
    import re
    ansi_escape = re.compile(r'\033\[[0-9;]*m')
    visible = ansi_escape.sub("", text)
    pad = max(0, width - len(visible))
    if align == ">":
        return " " * pad + text
    elif align == "^":
        l = pad // 2; r = pad - l
        return " " * l + text + " " * r
    else:
        return text + " " * pad

def _spread_color(val):
    if val > SPREAD_NET_THRESHOLD_PCT:
        return BG_OPP + FG_LIME + BOLD
    if val > 0:
        return FG_AMBER
    return FG_RED

def build_row(pair, bg_tk, mx_tk, gross, net, direction, opp_cnt, cyc, idx):
    bg    = BG_ROW_A if idx % 2 == 0 else BG_ROW_B
    hot   = net > SPREAD_NET_THRESHOLD_PCT
    if hot: bg = BG_OPP

    pc    = PAIR_COLORS.get(pair, FG_WHITE)
    pdsp  = pair.replace("_", "")

    def price_fmt(p):
        if p >= 1000: return f"{p:>12,.2f}  "
        if p >= 1:    return f"{p:>12,.4f}  "
        if p >= 0.01: return f"{p:>12,.6f}  "
        return f"{p:>12,.8f}  "

    def cell(txt, w, fg=FG_WHITE, align="<"):
        return bg + fg + _pad(txt, w, align) + RESET

    # Spread net colour
    sc    = _spread_color(net)
    ns    = (f"+{net:.4f}%" if net >= 0 else f"{net:.4f}%")
    gs    = (f"+{gross:.4f}%" if gross >= 0 else f"{gross:.4f}%")

    # Direction
    dc = FG_CYAN if hot else FG_GRAY
    dl = "Không có cơ hội" if not hot else ("MUA " + direction)

    # Opportunity indicator
    if hot:
        opp_str = f" ★ {opp_cnt}"
        opp_fg  = FG_LIME + BOLD
    elif opp_cnt > 0:
        opp_str = f" ◆ {opp_cnt}"
        opp_fg  = FG_AMBER
    else:
        opp_str = f" ○ {opp_cnt}"
        opp_fg  = FG_GRAY + DIM

    line = "".join([
        cell(" " + pdsp, C_PAIR,   fg=pc+BOLD),
        cell(price_fmt(bg_tk["bid"]), C_PRICE, fg=FG_WHITE if not hot else FG_LIME),
        cell(price_fmt(bg_tk["ask"]), C_PRICE, fg=FG_WHITE if not hot else FG_LIME),
        cell(price_fmt(mx_tk["bid"]), C_PRICE, fg=FG_SILVER),
        cell(price_fmt(mx_tk["ask"]), C_PRICE, fg=FG_SILVER),
        bg + FG_MINT  + _pad(gs, C_SPREAD, ">") + RESET,
        bg + sc       + _pad(ns, C_SPREAD, ">") + RESET,
        cell("  " + dl, C_DIR, fg=dc),
        bg + opp_fg   + _pad(opp_str, C_OPP, "^") + RESET,
        cell(str(cyc), C_CNT, fg=FG_GRAY + DIM, align=">"),
    ])
    return line

def print_dashboard(cycle, rows, total_opp, total_profit, start_t):
    clear_screen()
    W     = max(get_terminal_width(), 130)
    ls    = lat_stats()
    tstr  = now_time_vn()
    rt    = int(time.time() - start_t)
    h, m  = divmod(rt, 3600); m, s = divmod(m, 60)

    # ━━━ TOP BANNER ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    top_left  = f" 🚀  ARBITRAGE MONITOR v3.5  │  {tstr}"
    top_right = f"⏱ {h:02d}:{m:02d}:{s:02d}  │  Cycle #{cycle} "
    gap       = max(2, W - len(top_left) - len(top_right))
    banner    = BG_BANNER + BOLD + FG_AQUA + top_left + " " * gap + FG_GOLD + top_right + RESET
    print(banner)

    # ━━━ STAT BAR ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    s1 = f"  🎯 Cơ hội: {BOLD}{FG_LIME}{total_opp}{RESET}"
    s2 = f"  💰 Lợi nhuận LT: {BOLD}{FG_GOLD}+{total_profit:.4f} USDT{RESET}"
    s3 = f"  📐 Ngưỡng spread ròng: {FG_PINK}>{SPREAD_NET_THRESHOLD_PCT:.2f}%{RESET}"
    s4 = f"  💸 Phí ước tính: {FG_AMBER}{FEE_EST_PCT:.3f}%{RESET}"
    stat_line = BG_DEEP + s1 + "   " + s2 + "   " + s3 + "   " + s4
    print(stat_line + " " * max(0, W - 80) + RESET)

    # ━━━ DIVIDER ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    print(FG_GRAY + DIM + "━" * W + RESET)

    # ━━━ COLUMN HEADERS ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    hdrs = [
        ("♦ Cặp",        C_PAIR,   FG_GOLD,   "<"),
        ("Bitget BID",   C_PRICE,  FG_AQUA,   "<"),
        ("Bitget ASK",   C_PRICE,  FG_AQUA,   "<"),
        ("MEXC BID",     C_PRICE,  FG_VIOLET, "<"),
        ("MEXC ASK",     C_PRICE,  FG_VIOLET, "<"),
        ("Spread Gộp (%)", C_SPREAD, FG_MINT, ">"),
        ("Spread Ròng (%)", C_SPREAD, FG_LIME, ">"),
        ("♦ Hướng",      C_DIR,    FG_CYAN,   "<"),
        ("🏆 Cơ Hội",   C_OPP,    FG_PINK,   "^"),
        ("Lần C.",       C_CNT,    FG_GRAY,   ">"),
    ]
    hline = ""
    for txt, w, fg, al in hdrs:
        hline += BG_HEAD + BOLD + fg + _pad(" " + txt if al == "<" else txt, w, al) + RESET
    print(hline)
    print(FG_GRAY + DIM + "─" * W + RESET)

    # ━━━ DATA ROWS ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    for r in rows:
        print(r["line"])

    print(FG_GRAY + DIM + "━" * W + RESET)

    # ━━━ LATENCY FOOTER ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    lat_bar = (
        f"  🕐 Latency —"
        f"  Mean: {FG_GOLD}{BOLD}{ls['mean']}ms{RESET}"
        f"  p50: {FG_LIME}{ls['p50']}ms{RESET}"
        f"  p95: {FG_AMBER}{ls['p95']}ms{RESET}"
        f"  p99: {FG_RED}{ls['p99']}ms{RESET}"
        f"  │  Samples: {FG_WHITE}{ls['n']}{RESET}"
        f"  │  Pairs: {FG_AQUA}{len(PAIRS)}{RESET}"
        f"  │  Trigger: {FG_PINK}{BOLD}>{SPREAD_NET_THRESHOLD_PCT:.2f}%{RESET}"
    )
    print(BG_FOOTER + lat_bar + " " * 10 + RESET)

    # ━━━ LOG PATHS ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    print(
        FG_GRAY + DIM +
        f"  📁 Logs → {OPPORTUNITY_LOG_FILE}  │  {LATENCY_LOG_FILE}  │  {SNAPSHOT_LOG_FILE}"
        f"    [Ctrl+C để dừng]" + RESET
    )

# ─── SUMMARY ────────────────────────────────────────────────────────────────────
def print_summary():
    if not os.path.exists(OPPORTUNITY_LOG_FILE):
        return
    profits, lats, by_pair = [], [], {}
    with open(OPPORTUNITY_LOG_FILE, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            profits.append(safe_float(row.get("profit_theoretical_usdt")))
            lats.append(safe_float(row.get("latency_ms")))
            p = row.get("pair", "?")
            by_pair[p] = by_pair.get(p, 0) + 1

    if not profits:
        print("\nChưa có cơ hội arbitrage nào. Thử giảm SPREAD_NET_THRESHOLD_PCT.")
        return

    lats.sort()
    n = len(lats)
    p = lambda q: lats[int((n - 1) * q)]

    W = 64
    print(f"\n{BG_BANNER}{BOLD}{FG_AQUA}{'═' * W}{RESET}")
    print(f"{BG_BANNER}{BOLD}{FG_GOLD}  ✅  FINAL SUMMARY — Part C Arbitrage Paper Bot  v3.5{' ' * 4}{RESET}")
    print(f"{BG_DEEP}{FG_GRAY}{'─' * W}{RESET}")
    print(f"  {FG_WHITE}Total opportunities   : {FG_LIME}{BOLD}{len(profits)}{RESET}")
    print(f"  {FG_WHITE}Total theoretical P&L : {FG_GOLD}{BOLD}+{sum(profits):.6f} USDT{RESET}")
    print(f"  {FG_WHITE}Latency mean          : {FG_AMBER}{mean(lats):.2f} ms{RESET}")
    print(f"  {FG_WHITE}Latency p50           : {FG_LIME}{p(.50):.2f} ms{RESET}")
    print(f"  {FG_WHITE}Latency p95           : {FG_AQUA}{p(.95):.2f} ms{RESET}")
    print(f"  {FG_WHITE}Latency p99           : {FG_RED}{p(.99):.2f} ms{RESET}")
    print(f"  {FG_WHITE}Best pair             : {FG_PINK}{BOLD}{max(by_pair, key=by_pair.get)}{RESET}")
    print(f"  {FG_WHITE}Opportunities/pair    : {FG_VIOLET}{dict(sorted(by_pair.items(), key=lambda x: -x[1]))}{RESET}")
    print(f"{BG_BANNER}{FG_AQUA}{'═' * W}{RESET}\n")

# ─── MAIN LOOP ──────────────────────────────────────────────────────────────────
def main():
    # Enable ANSI on Windows
    if os.name == "nt":
        os.system("color")
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetConsoleMode(k.GetStdHandle(-11), 7)
        except Exception:
            pass

    ensure_csv_files()
    clear_screen()

    # ── Boot splash ─────────────────────────────────────────────────────────────
    splash = [
        f"{BG_BANNER}{BOLD}{FG_AQUA}",
        f"  {'━' * 56}  ",
        f"  🚀  PART C — CROSS-EXCHANGE ARBITRAGE PAPER BOT  v3.5  ",
        f"       Bitget  ←→  MEXC  │  Public API  │  No real orders  ",
        f"  {'━' * 56}  ",
        RESET,
    ]
    print("\n".join(splash))
    pairs_str = "  ".join(p.replace("_", "/") for p in PAIRS)
    print(f"  {FG_GOLD}Cặp theo dõi:{RESET} {FG_CYAN}{pairs_str}{RESET}")
    print(f"  {FG_GRAY}Khởi động trong 2 giây...{RESET}\n")
    time.sleep(2)

    cycle        = 0
    total_opp    = 0
    total_profit = 0.0
    start_t      = time.time()
    table_rows   = []
    pair_counts  = {p: 0 for p in PAIRS}
    pair_opp     = {p: 0 for p in PAIRS}

    while True:
        cycle      += 1
        cycle_start = time.time()
        new_rows    = []

        for idx, pair in enumerate(PAIRS):
            try:
                bg_tk = get_bitget_ticker(pair)
                mx_tk = get_mexc_ticker(pair)

                bg2mx = evaluate_direction(pair, bg_tk, mx_tk)
                mx2bg = evaluate_direction(pair, mx_tk, bg_tk)

                net1 = bg2mx["spread_pct_net"]
                net2 = mx2bg["spread_pct_net"]

                if net1 >= net2:
                    best_net  = net1
                    gross     = bg2mx["spread_pct_gross"]
                    direction = "MEXC → BÁN BITGET"
                    buy_ex    = "Bitget"
                else:
                    best_net  = net2
                    gross     = mx2bg["spread_pct_gross"]
                    direction = "BITGET → BÁN MEXC"
                    buy_ex    = "MEXC"

                status = "OPPORTUNITY" if max(net1, net2) > SPREAD_NET_THRESHOLD_PCT else "NO_OPPORTUNITY"
                write_snapshot(pair, bg_tk, mx_tk, net1, net2, status)

                recv_ts = max(bg_tk["receive_ts_ms"], mx_tk["receive_ts_ms"])
                det_ts  = now_ms()
                update_latency(det_ts - recv_ts)

                for opp in [bg2mx, mx2bg]:
                    if opp["spread_pct_net"] > SPREAD_NET_THRESHOLD_PCT:
                        write_opportunity(opp)
                        total_opp    += 1
                        total_profit += opp["profit_theoretical_usdt"]
                        pair_opp[pair] += 1

                if status == "NO_OPPORTUNITY":
                    write_no_opportunity_latency(pair, buy_ex, recv_ts, det_ts)

                pair_counts[pair] += 1

                line = build_row(pair, bg_tk, mx_tk, gross, best_net,
                                 direction, pair_opp[pair], pair_counts[pair], idx)
                new_rows.append({"pair": pair, "line": line})

            except KeyboardInterrupt:
                raise
            except Exception as e:
                pdsp = pair.replace("_", "")
                err_line = (
                    BG_ROW_B + FG_RED + BOLD + f" {pdsp:<{C_PAIR-1}}" + RESET +
                    BG_ROW_B + FG_GRAY + DIM  + "    —         " * 4 + RESET +
                    BG_ROW_B + FG_RED  + f" ERR{'':{C_SPREAD-4}}" + RESET +
                    BG_ROW_B + FG_RED  + f" {str(e)[:C_DIR-2]:<{C_DIR-1}}" + RESET +
                    BG_ROW_B + FG_GRAY + "  Đang tải...".center(C_OPP + C_CNT) + RESET
                )
                new_rows.append({"pair": pair, "line": err_line})

        table_rows = new_rows
        print_dashboard(cycle, table_rows, total_opp, total_profit, start_t)

        elapsed = time.time() - cycle_start
        time.sleep(max(0.01, POLL_INTERVAL_SECONDS - elapsed))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{FG_AMBER}  Đang dừng bot...{RESET}")
        print_summary()
