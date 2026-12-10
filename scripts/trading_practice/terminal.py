"""盘感练习交易终端：本地网页版操作界面（仿看盘软件布局），驱动 `practice.py` 引擎。

只是引擎的另一个入口：下单、推进、规则等操作都转成 `practice.py` 的命令行参数在进程内执行，
撮合、记账与防泄露口径与命令行完全一致。行情快照只取已放出的 K 线（`features`），
不向页面暴露 `vault.bin`、真实日期或未放出的数据。

同时静态托管 `tmp/trading-practice/`（会话 `chart.html`、`journal.html`），但拒绝 `.bin` 文件。

终端里的每次操作追加到会话目录 `terminal_log.jsonl`，供助手了解用户在页面上做了什么。

用法（仓库根目录）::

    apps/api/.venv/Scripts/python.exe scripts/trading_practice/terminal.py [--port 8765]

打开 http://localhost:8765/ 。只监听 127.0.0.1。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import mimetypes
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import practice as P  # noqa: E402

HERE = Path(__file__).resolve().parent
PAGE = HERE / "terminal.html"
# 页面可以触发的引擎命令；report / stats / journal 留给助手在复盘环节运行
ALLOWED = {"new", "order", "next", "end", "rule", "peer", "watch", "levels", "ind"}
# 会修改会话状态、需要写入操作日志的命令
MUTATING = {"new", "order", "next", "end", "rule", "peer", "watch"}
LOCK = threading.Lock()


# ---------------------------------------------------------------- 引擎调用
def run_engine(argv: list[str]) -> tuple[bool, str]:
    """在进程内执行一条引擎命令并捕获输出。

    Args:
        argv: 不含程序名的命令行参数，如 ["next", "--n", "1"]。

    Returns:
        (是否成功, 标准输出与错误信息)。
    """
    if not argv or argv[0] not in ALLOWED:
        return False, f"终端不支持命令：{argv[0] if argv else '(空)'}"
    buf = io.StringIO()
    ok = True
    with contextlib.redirect_stdout(buf):
        try:
            a = P.build_parser().parse_args(argv)
            getattr(P, f"cmd_{a.cmd}")(a)
        except SystemExit as e:
            # argparse 与引擎都用 sys.exit 报错；code 为 0/None 表示正常退出
            if e.code not in (0, None):
                ok = False
                if isinstance(e.code, str):
                    print(e.code)
        except Exception as e:  # noqa: BLE001 页面需要看到任何引擎异常
            ok = False
            print(f"{type(e).__name__}: {e}")
    return ok, buf.getvalue().strip()


def log_action(argv: list[str], ok: bool, out: str) -> None:
    """把页面操作追加到当前会话的 terminal_log.jsonl。"""
    if not P.CURRENT.exists():
        return
    p = P.SESS_DIR / P.CURRENT.read_text().strip()
    if not p.exists():
        return
    rec = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "argv": argv,
        "ok": ok,
        "output": out,
    }
    with (p / "terminal_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 快照
def _num(v: Any, nd: int = 2) -> float | None:
    """数值转 JSON 友好的浮点（NaN / None → None）。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, nd)


def _col(df: pd.DataFrame, name: str, nd: int = 2) -> list[float | None]:
    """取指标列为列表。"""
    return [_num(v, nd) for v in df[name]]


def _series(df: pd.DataFrame) -> dict[str, Any]:
    """K 线与图表用到的指标列（日线、周线共用）。"""
    return {
        "ohlc": [[_num(r.open), _num(r.high), _num(r.low), _num(r.close)] for r in df.itertuples()],
        "vol": _col(df, "vol", 1),
        "chg": _col(df, "chg"),
        "vol_ratio": _col(df, "vol_ratio"),
        **{f"ma{n}": _col(df, f"ma{n}") for n in (5, 10, 20, 60, 120)},
        **{
            k: _col(df, k)
            for k in (
                "boll_up", "boll_low", "dif", "dea", "macd", "k", "d", "j",
                "rsi6", "rsi14", "adx", "pdi", "mdi",
            )
        },
        "obv": _col(df, "obv", 1),
        "obv_ma20": _col(df, "obv_ma20", 1),
    }  # fmt: skip


def version() -> dict[str, Any]:
    """当前会话 ID 与状态文件修改时间，页面据此判断是否需要刷新。"""
    if not P.CURRENT.exists():
        return {"session": None, "mtime": None}
    sid = P.CURRENT.read_text().strip()
    f = P.SESS_DIR / sid / "state.json"
    return {"session": sid, "mtime": f.stat().st_mtime if f.exists() else None}


def snapshot() -> dict[str, Any]:
    """当前会话的可见快照：已放出的 K 线与周线、指标、账户、委托、成交、决策与规则。

    Returns:
        供页面渲染的字典；没有会话时只含 session=None 与指数列表。
    """
    if not P.CURRENT.exists() or not (P.SESS_DIR / P.CURRENT.read_text().strip()).exists():
        with P.db() as conn:
            return {"session": None, "names": P.index_names(conn)}
    p, state, vault = P.load()
    c = state["cursor"]
    df = P.features(state, vault)
    wk = P.weekly_frame(state, vault)
    last = df.iloc[-1]
    close = float(last.close)
    nav = state["cash"] + state["units"] * close
    base_close = vault["bars"][state["hist"] - 1][3]
    peers = []
    for code in dict.fromkeys(state["watch"] + state["peers_seen"]):
        if not P.full_peer(vault, code, c):
            continue
        rows = vault["peers"][code][:c]
        s = pd.Series([r[3] for r in rows])
        peers.append({
            "code": code,
            "name": state["names"].get(code, code),
            "watch": code in state["watch"],
            "norm": (s / s.iloc[0] * P.PRICE_BASE).round(2).tolist(),
            "chg": _num((s.iloc[-1] / s.iloc[-2] - 1) * 100) if len(s) > 1 else None,
            "since0": _num((s.iloc[-1] / s.iloc[state["hist"] - 1] - 1) * 100)
            if len(s) >= state["hist"] else None,
        })  # fmt: skip
    ma_dev = {n: _num((close / last[f"ma{n}"] - 1) * 100) for n in (5, 10, 20, 60, 120)}
    pe = P.valuation(p, state, vault)
    ind = {
        "ma": {n: _num(last[f"ma{n}"]) for n in (5, 10, 20, 60, 120)},
        "ma_dev": ma_dev,
        "dif": _num(last.dif),
        "dea": _num(last.dea),
        "macd": _num(last.macd),
        "macd_prev": _num(df.macd.iloc[-2]) if len(df) > 1 else None,
        "rsi6": _num(last.rsi6, 1),
        "rsi14": _num(last.rsi14, 1),
        "k": _num(last.k, 1),
        "d": _num(last.d, 1),
        "j": _num(last.j, 1),
        "boll_up": _num(last.boll_up),
        "boll_low": _num(last.boll_low),
        "pctb": _num(last.pctb),
        "bandwidth": _num(last.bandwidth * 100),
        "atr14": _num(last.atr14),
        "atr_pct": _num(last.atr14 / close * 100),
        "vol_ratio": _num(last.vol_ratio),
        "vol_ratio5": _num(last.vol_ratio5),
        "adx": _num(last.adx, 1),
        "pdi": _num(last.pdi, 1),
        "mdi": _num(last.mdi, 1),
        "obv_r20": _num(last.obv_r20),
        "ret": {
            n: _num((close / df.close.iloc[-1 - n] - 1) * 100) for n in (5, 20, 60) if len(df) > n
        },
        "dd_from_high": _num((close / df.close.max() - 1) * 100),
        "pe_pct": _num(pe, 1),
    }
    navs = [
        {"day": x[0], "nav": _num(x[1], 0), "w": _num(x[2], 4), "close": _num(x[3])}
        for x in state["nav"]
    ]
    position = None
    if state["units"]:
        mv = state["units"] * close
        position = {
            "side": "long" if state["units"] > 0 else "short",
            "units": _num(state["units"], 2),
            "avg_cost": _num(state["avg_cost"]),
            "market_value": _num(mv, 0),
            "float_pnl": _num(state["units"] * (close - state["avg_cost"]), 0),
            "float_pct": _num(
                (close / state["avg_cost"] - 1) * 100 * (1 if state["units"] > 0 else -1)
            ),
            "open_day": state["pos_open_day"],
        }
    stop_atr = None
    if state["stop"] and last.atr14 and not math.isnan(last.atr14):
        stop_atr = _num(abs(close - state["stop"]) / last.atr14)
    return {
        "session": state["id"],
        "code": state["code"],
        "name": state["name"],
        "names": state["names"],
        "hist": state["hist"],
        "days": state["days"],
        "allow_short": state["allow_short"],
        "finished": state["finished"],
        "day": int(last.day),
        "remaining": len(vault["bars"]) - c,
        "bars": {"day": [int(d) for d in df["day"]], **_series(df)},
        "wbars": {
            "day": [int(w) for w in wk["week"]],
            "span": [f"{int(a)}~{int(b)}" for a, b in zip(wk["first"], wk["last"], strict=True)],
            "partial": bool(wk["partial"].iloc[-1]) if len(wk) else False,
            **_series(wk),
        },
        "ind": ind,
        "account": {
            "nav": _num(nav, 0),
            "ret": _num((nav / P.INIT_CASH - 1) * 100),
            "cash": _num(state["cash"], 0),
            "weight": _num(P.weight(state, close) * 100, 1),
            # 撤单要以当前精确仓位为目标，引擎才会判定为"无变化"并清掉挂单
            "weight_exact": P.weight(state, close),
            "bh": _num((close / base_close - 1) * 100),
            "realized": _num(state["realized"], 0),
            "costs": _num(state["costs"], 0),
            "stop": state["stop"],
            "tp": state["tp"],
            "stop_atr": stop_atr,
        },
        "position": position,
        "pending": state["pending"],
        "trades": state["trades"],
        "decisions": state["decisions"],
        "events": state["events"],
        "rules": state["rules"],
        "nav": navs,
        "peers": peers,
        "status": P.status_line(state, vault),
    }


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    """终端页面、JSON 接口与练习目录静态文件。"""

    def log_message(self, fmt: str, *args: Any) -> None:
        """静默访问日志（轮询请求很多）。"""

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        """发送响应。"""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: Any, code: int = 200) -> None:
        """发送 JSON。"""
        self._send(
            code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        )

    def do_GET(self) -> None:  # noqa: N802 http.server 约定的方法名
        """页面、快照与静态文件。"""
        path = unquote(urlparse(self.path).path)
        try:
            if path in ("/", "/terminal", "/terminal.html"):
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/echarts.min.js":
                if P.ECHARTS_LOCAL.exists():
                    self._send(200, P.ECHARTS_LOCAL.read_bytes(), "text/javascript")
                else:
                    self.send_response(302)
                    self.send_header("Location", P.ECHARTS_CDN)
                    self.end_headers()
            elif path == "/api/version":
                self._json(version())
            elif path == "/api/state":
                with LOCK:
                    self._json(snapshot())
            else:
                self._static(path)
        except Exception as e:  # noqa: BLE001 返回给页面显示
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _static(self, path: str) -> None:
        """托管练习目录文件，拒绝 vault 与目录穿越。"""
        f = (P.DATA_ROOT / path.lstrip("/")).resolve()
        root = P.DATA_ROOT.resolve()
        if root not in f.parents or f.suffix == ".bin" or not f.is_file():
            self._send(404, b"not found", "text/plain")
            return
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/"):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def do_POST(self) -> None:  # noqa: N802 http.server 约定的方法名
        """执行一条引擎命令，返回输出与最新快照。"""
        if urlparse(self.path).path != "/api/cmd":
            self._json({"error": "not found"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            argv = [str(x) for x in body.get("argv", [])]
            with LOCK:
                ok, out = run_engine(argv)
                if argv and argv[0] in MUTATING:
                    log_action(argv, ok, out)
                snap = snapshot()
            self._json({"ok": ok, "output": out, "state": snap})
        except Exception as e:  # noqa: BLE001 返回给页面显示
            self._json({"ok": False, "output": f"{type(e).__name__}: {e}"}, 500)


def main() -> None:
    """启动本地终端服务。"""
    ap = argparse.ArgumentParser(description="盘感练习交易终端（本地网页）")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"盘感练习终端：http://localhost:{a.port}/", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
