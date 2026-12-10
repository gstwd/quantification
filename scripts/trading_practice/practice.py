"""盲测指数模拟交易练习引擎（盘感练习技能的配套脚本）。

只读数据库：从 `index_daily_bar` / `index_valuation` 读取历史行情，随机或按条件选取一段
窗口，逐日放出数据，记录用户的观点、订单与仓位，结束后生成复盘报告。不写任何业务表，
不属于平台功能。

防泄露设计：完整窗口数据压缩存放在会话目录 `vault.bin`，命令只输出已放出的数据；价格以
首根展示 K 线收盘 = 1000 归一化，成交量以前 20 日均量 = 100 归一化，日期隐藏；`report`
只能在本局结束后运行。

会话数据写在仓库 `tmp/trading-practice/sessions/<会话ID>/`（已被 git 忽略）。

用法（仓库根目录，使用 apps/api 虚拟环境的 Python）::

    apps/api/.venv/Scripts/python.exe scripts/trading_practice/practice.py <命令> [参数]

命令一览见 `--help`；表达式条件（`next --until`、`rule add --expr`）可用的变量见
`exprvars` 命令。
"""

from __future__ import annotations

import argparse
import ast
import base64
import json
import math
import random
import sys
import time
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from quant_etf_api.config.settings import get_settings

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
DATA_ROOT = REPO / "tmp" / "trading-practice"
SESS_DIR = DATA_ROOT / "sessions"
CURRENT = DATA_ROOT / "current.txt"
ECHARTS_LOCAL = REPO / "apps" / "web" / "node_modules" / "echarts" / "dist" / "echarts.min.js"
ECHARTS_CDN = "https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"

INIT_CASH = 1_000_000.0
COMMISSION = 0.00025
SLIPPAGE = 0.0005
PRICE_BASE = 1000.0
# 盈亏比参考线（墨菲《金融市场技术分析》：潜在盈利至少为潜在亏损的 3 倍）
RR_REF = 3.0
# 周线按每 5 个已放出的交易日合成，不用真实日历周：节假日造成的短周会泄露时间段
WEEK = 5
# 宽基池：历史都早于 2007 年，指数是否存在不会泄露时间段
BROAD_POOL = ["000001", "000016", "000300", "000905", "000852", "000903"]
DEFAULT_WATCH = "000001,000300,000852"

REGIME_CN = {
    "up": "单边上涨",
    "down": "单边下跌",
    "range": "震荡",
    "v": "急跌反弹",
    "mixed": "温和趋势/混合",
}

# 表达式可用变量及中文说明（prev_ 前缀取前一日值）
FEATURE_DOC = {
    "open": "开盘",
    "high": "最高",
    "low": "最低",
    "close": "收盘",
    "chg": "当日涨跌幅（%）",
    "vol": "成交量（前 20 日均量=100 的归一化值）",
    "vol_ratio": "当日量 / 前 20 日均量",
    "vol_ratio5": "当日量 / 前 5 日均量",
    "ma5": "5 日均线",
    "ma10": "10 日均线",
    "ma20": "20 日均线",
    "ma60": "60 日均线",
    "ma120": "120 日均线",
    "dif": "MACD DIF",
    "dea": "MACD DEA",
    "macd": "MACD 柱（2×(DIF−DEA)）",
    "rsi6": "RSI6",
    "rsi14": "RSI14",
    "k": "KDJ K",
    "d": "KDJ D",
    "j": "KDJ J",
    "boll_up": "布林上轨",
    "boll_low": "布林下轨",
    "pctb": "布林 %b",
    "bandwidth": "布林带宽",
    "atr14": "ATR14",
    "adx": "ADX14（Wilder 平滑的趋势强度，不分方向；常用 ≥25 有趋势、<20 无趋势作参考）",
    "pdi": "+DI14（上升方向动量）",
    "mdi": "−DI14（下降方向动量）",
    "obv": "能量潮 OBV（从可见第一根 K 线起累计，绝对值无意义，只看方向与背离）",
    "obv_ma20": "OBV 的 20 日均线",
    "obv_r20": "近 20 日 OBV 变化 / 近 20 日总量（−1~1，正值表示上涨日量能占优）",
}

# DMI / ADX 周期：Wilder 原始口径
DMI_PERIOD = 14


# ---------------------------------------------------------------- 数据访问
def db() -> psycopg.Connection:
    """按平台配置连接数据库，远程库偶发断连时重试。

    Returns:
        psycopg 连接。

    Raises:
        psycopg.OperationalError: 重试 4 次仍失败时抛出。
    """
    url = get_settings().database_url.replace("postgresql+psycopg://", "postgresql://")
    for k in range(4):
        try:
            return psycopg.connect(url, connect_timeout=15)
        except psycopg.OperationalError:
            if k == 3:
                raise
            time.sleep(2)
    raise RuntimeError("unreachable")


def load_bars(conn: psycopg.Connection, code: str) -> pd.DataFrame:
    """读取单个指数全部日线。

    Args:
        conn: 数据库连接。
        code: 指数代码。

    Returns:
        按日期升序的 DataFrame，列为 date/open/high/low/close/volume。
    """
    rows = conn.execute(
        "select trade_date, open_price, high_price, low_price, close_price, volume "
        "from index_daily_bar where index_code=%s order by trade_date",
        (code,),
    ).fetchall()
    return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])


def index_names(conn: psycopg.Connection) -> dict[str, str]:
    """读取全部基准指数的代码与中文名。

    Args:
        conn: 数据库连接。

    Returns:
        代码到中文名的映射。
    """
    rows = conn.execute("select index_code, name_cn from benchmark_index order by index_code")
    return dict(rows.fetchall())


# ---------------------------------------------------------------- 会话存取
def _enc(obj: Any) -> str:
    """把对象压缩编码为文本，避免直接打开 vault 时一眼看到后续行情。"""
    return base64.b64encode(zlib.compress(json.dumps(obj, default=str).encode())).decode()


def _dec(s: str) -> Any:
    """解码 `_enc` 生成的文本。"""
    return json.loads(zlib.decompress(base64.b64decode(s)))


def sess_path() -> Path:
    """返回当前会话目录；没有进行中的练习时退出。"""
    if not CURRENT.exists():
        sys.exit("没有进行中的练习，先运行 new")
    return SESS_DIR / CURRENT.read_text().strip()


def load() -> tuple[Path, dict[str, Any], dict[str, Any]]:
    """读取当前会话的公开状态与 vault，并补齐存量会话缺少的字段。

    Returns:
        (会话目录, 状态, vault)。
    """
    p = sess_path()
    state = json.loads((p / "state.json").read_text(encoding="utf-8"))
    vault = _dec((p / "vault.bin").read_text())
    state.setdefault("watch", [])
    state.setdefault("rules", [])
    state.setdefault("names", {})
    state.setdefault("peers_seen", [])
    return p, state, vault


def save(p: Path, state: dict[str, Any], vault: dict[str, Any] | None = None) -> None:
    """写回会话状态；vault 只在有新缓存数据时写。"""
    (p / "state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    if vault is not None:
        (p / "vault.bin").write_text(_enc(vault))


def day_no(state: dict[str, Any], i: int) -> int:
    """K 线下标转练习日编号：历史为 <=0，练习期从 1 开始。"""
    return i - state["hist"] + 1


def cur_close(state: dict[str, Any], vault: dict[str, Any]) -> float:
    """当前已放出最后一根 K 线的收盘价。"""
    return vault["bars"][state["cursor"] - 1][3]


def weight(state: dict[str, Any], price: float) -> float:
    """按给定价格计算当前仓位占净值比例（空头为负）。"""
    nav = state["cash"] + state["units"] * price
    return state["units"] * price / nav if nav else 0.0


# ---------------------------------------------------------------- 选题
def classify(closes: np.ndarray, lows: np.ndarray) -> str:
    """按练习期走势给窗口贴行情类型标签（结束后才公布）。

    Args:
        closes: 练习期（含第 0 天）收盘序列。
        lows: 同期最低价序列。

    Returns:
        up / down / range / v / mixed 之一。
    """
    r = closes[-1] / closes[0] - 1
    dd = (closes / np.maximum.accumulate(closes) - 1).min()
    if dd < -0.15 and closes[-1] > lows.min() * 1.12:
        return "v"
    if r > 0.10:
        return "up"
    if r < -0.10:
        return "down"
    if abs(r) < 0.06:
        return "range"
    return "mixed"


def peer_rows(
    conn: psycopg.Connection, code: str, dates: list[str]
) -> list[list[float | None] | None]:
    """取另一指数在同一批日期上的 OHLC，缺数据的日期为 None。"""
    df = load_bars(conn, code)
    m = {d.isoformat(): r for d, r in zip(df["date"], df[["open", "high", "low", "close"]].values)}
    out: list[list[float | None] | None] = []
    for d in dates:
        r = m.get(d)
        if r is None or pd.isna(r[3]):
            out.append(None)
        else:
            out.append([None if pd.isna(x) else float(x) for x in r])
    return out


def cmd_new(a: argparse.Namespace) -> None:
    """开一局新练习：选窗口、归一化、建会话目录并展示开局 K 线。"""
    conn = db()
    names = index_names(conn)
    if a.index:
        codes = [a.index]
    elif a.pool == "broad":
        codes = BROAD_POOL
    else:
        codes = list(names)
    n = a.hist + a.days
    rng = random.Random(a.seed)
    cache: dict[str, pd.DataFrame] = {}
    for _ in range(400):
        code = rng.choice(codes)
        if code not in cache:
            cache[code] = load_bars(conn, code)
        df = cache[code]
        if len(df) < n:
            continue
        cutoff = df["date"].iloc[-1] - timedelta(days=int(a.recent_months * 30.5))
        ok = (df[["open", "high", "low", "close"]].notna().all(axis=1) & (df["close"] > 0)).to_numpy()
        last_ok = int((df["date"] <= cutoff).sum())
        starts = [i for i in range(0, last_ok - n + 1) if ok[i : i + n].all()]
        if not starts:
            continue
        s = rng.choice(starts)
        w = df.iloc[s : s + n].reset_index(drop=True)
        fut = w.iloc[a.hist - 1 :]
        reg = classify(fut["close"].to_numpy(float), fut["low"].to_numpy(float))
        if a.regime != "any" and reg != a.regime:
            continue
        break
    else:
        sys.exit("没找到符合条件的窗口，可放宽 --regime / --recent-months / --pool")

    pscale = PRICE_BASE / float(w["close"].iloc[0])
    v0 = float(w["volume"].iloc[:20].mean()) or 1.0
    dates = [d.isoformat() for d in w["date"]]
    watch = [c.strip() for c in a.watch.split(",") if c.strip() and c.strip() != code]
    vault: dict[str, Any] = {
        "code": code,
        "dates": dates,
        "raw": w[["open", "high", "low", "close"]].astype(float).round(4).values.tolist(),
        "pscale": pscale,
        "bars": (w[["open", "high", "low", "close"]].astype(float) * pscale)
        .round(2)
        .values.tolist(),
        "vol": (w["volume"].fillna(0).astype(float) / v0 * 100).round(1).tolist(),
        "regime": reg,
        "peers": {c: peer_rows(conn, c, dates) for c in watch if c in names},
        "pe": None,
    }
    sid = datetime.now().strftime("%Y%m%d-%H%M%S")
    p = SESS_DIR / sid
    p.mkdir(parents=True)
    state: dict[str, Any] = {
        "id": sid,
        "code": code,
        "name": names[code],
        "names": names,
        "hist": a.hist,
        "days": a.days,
        "allow_short": a.short,
        "cursor": a.hist,
        "cash": INIT_CASH,
        "units": 0.0,
        "stop": None,
        "tp": None,
        "pending": None,
        "nav": [[0, INIT_CASH, 0.0, vault["bars"][a.hist - 1][3]]],
        "trades": [],
        "decisions": [],
        "events": [],
        "rules": [],
        "watch": [c for c in watch if full_peer(vault, c, len(dates))],
        "pos_open_day": None,
        "avg_cost": 0.0,
        "roundtrips": [],
        "realized": 0.0,
        "costs": 0.0,
        "finished": False,
        "peers_seen": [],
    }
    save(p, state, vault)
    CURRENT.write_text(sid)
    print(
        f"新练习 {sid}：{names[code]}（{code}）  历史 {a.hist} 根，练习期最多 {a.days} 个交易日"
        f"  做空：{'允许' if a.short else '不允许'}"
    )
    show(state, vault, 12)


def full_peer(vault: dict[str, Any], code: str, upto: int) -> bool:
    """同期指数在前 upto 根 K 线上是否完整，不完整的不展示（避免泄露时段）。"""
    rows = vault["peers"].get(code)
    return bool(rows) and all(r is not None for r in rows[:upto])


# ---------------------------------------------------------------- 指标
def features(state: dict[str, Any], vault: dict[str, Any]) -> pd.DataFrame:
    """只用已放出的 K 线计算全部技术指标，避免任何前视。

    Returns:
        每行一根已放出 K 线，列含 `FEATURE_DOC` 中的全部变量以及 day。
    """
    c_ = state["cursor"]
    df = pd.DataFrame(vault["bars"][:c_], columns=["open", "high", "low", "close"])
    df["vol"] = vault["vol"][:c_]
    df["day"] = [day_no(state, i) for i in range(c_)]
    c, h, low = df["close"], df["high"], df["low"]
    df["chg"] = c.pct_change() * 100
    for n in (5, 10, 20, 60, 120):
        df[f"ma{n}"] = c.rolling(n).mean()
    df["dif"] = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    df["dea"] = df["dif"].ewm(span=9, adjust=False).mean()
    df["macd"] = 2 * (df["dif"] - df["dea"])
    d = c.diff()
    for n in (6, 14):
        up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
        dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
        df[f"rsi{n}"] = (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(100.0)
    llv, hhv = low.rolling(9).min(), h.rolling(9).max()
    rsv = ((c - llv) / (hhv - llv) * 100).fillna(50)
    df["k"] = rsv.ewm(alpha=1 / 3, adjust=False).mean()
    df["d"] = df["k"].ewm(alpha=1 / 3, adjust=False).mean()
    df["j"] = 3 * df["k"] - 2 * df["d"]
    sd = c.rolling(20).std()
    df["boll_up"] = df["ma20"] + 2 * sd
    df["boll_low"] = df["ma20"] - 2 * sd
    df["pctb"] = (c - df["boll_low"]) / (4 * sd)
    df["bandwidth"] = 4 * sd / df["ma20"]
    tr = pd.concat([h - low, (h - c.shift()).abs(), (low - c.shift()).abs()], axis=1).max(axis=1)
    df["atr14"] = tr.rolling(14).mean()
    df["vol_ratio"] = df["vol"] / df["vol"].shift(1).rolling(20).mean()
    df["vol_ratio5"] = df["vol"] / df["vol"].shift(1).rolling(5).mean()
    _add_dmi(df, tr)
    _add_obv(df)
    return df


def _add_dmi(df: pd.DataFrame, tr: pd.Series) -> None:
    """按 Wilder 口径计算 +DI、−DI 与 ADX，写入 df。

    方向动量只取当日高点上移与低点下移中较大且为正的一侧；+DI / −DI 为方向动量与真实波幅
    的 Wilder 平滑之比，ADX 为 DX 的 Wilder 平滑。递推需要预热，+DI / −DI 前 N 根、ADX 前
    2N−1 根不输出。

    Args:
        df: `features` 正在构造的指标表，含 high / low 列。
        tr: 与 df 对齐的真实波幅序列。
    """
    n = DMI_PERIOD
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)

    def wilder(s: pd.Series) -> pd.Series:
        """Wilder 平滑（等价于 alpha=1/N 的指数平均）。"""
        return s.ewm(alpha=1 / n, adjust=False).mean()

    atr_w = wilder(tr).replace(0, np.nan)
    pdi = 100 * wilder(plus_dm) / atr_w
    mdi = 100 * wilder(minus_dm) / atr_w
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    adx = wilder(dx.fillna(0.0))
    pos = pd.Series(range(len(df)), index=df.index)
    df["pdi"] = pdi.where(pos >= n)
    df["mdi"] = mdi.where(pos >= n)
    df["adx"] = adx.where(pos >= 2 * n - 1)


def _add_obv(df: pd.DataFrame) -> None:
    """计算能量潮 OBV、其 20 日均线和近 20 日净量比，写入 df。

    OBV 从第一根 K 线起累计：收涨加当日量、收跌减当日量、平盘不变。起点不同绝对值就不同，
    所以只用于看方向、均线关系与背离；净量比 = 近 20 日 OBV 变化 / 近 20 日总量，与起点无关。

    Args:
        df: `features` 正在构造的指标表，含 close / vol 列。
    """
    signed = np.sign(df["close"].diff()).fillna(0.0) * df["vol"]
    df["obv"] = signed.cumsum()
    df["obv_ma20"] = df["obv"].rolling(20).mean()
    total = df["vol"].rolling(20).sum().replace(0, np.nan)
    df["obv_r20"] = signed.rolling(20).sum() / total


def trend_volume_lines(df: pd.DataFrame, digits: int = 1) -> list[str]:
    """`ind` 快照中的 DMI 与 OBV 两行，盘感练习与模拟盘共用。

    Args:
        df: `features` 的结果。
        digits: ADX / DI 的小数位。

    Returns:
        可直接打印的文本行；指标尚在预热期时给出说明。
    """
    r = df.iloc[-1]
    lines: list[str] = []
    if math.isnan(r.adx):
        lines.append(f"  DMI  预热中（需要 {2 * DMI_PERIOD - 1} 根 K 线）")
    else:
        prev = df.adx.iloc[-6] if len(df) > 5 else float("nan")
        trend = (
            ""
            if math.isnan(prev)
            else f"（5日前 {prev:.{digits}f}，{'上升' if r.adx > prev else '回落'}）"
        )
        side = "+DI 在上" if r.pdi > r.mdi else "−DI 在上"
        lines.append(
            f"  DMI  ADX {r.adx:.{digits}f}{trend}  +DI {r.pdi:.{digits}f}  −DI {r.mdi:.{digits}f}"
            f"  {side}"
        )
    if math.isnan(r.obv_ma20):
        lines.append("  OBV  预热中（需要 20 根 K 线）")
    else:
        where = "上方" if r.obv > r.obv_ma20 else "下方"
        lines.append(f"  OBV  位于 20 日均线{where}  近20日净量比 {r.obv_r20:+.2f}")
    return lines


class Expr:
    """受限条件表达式：只允许指标变量、数字、比较、四则运算与 and/or/not。"""

    _ALLOWED = (
        ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub,
        ast.Compare, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq,
        ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Name, ast.Load, ast.Constant,
    )  # fmt: skip

    def __init__(self, text: str) -> None:
        """解析并校验表达式。

        Raises:
            SystemExit: 含不允许的语法或未知变量时退出。
        """
        self.text = text
        tree = ast.parse(text, mode="eval")
        for node in ast.walk(tree):
            if not isinstance(node, self._ALLOWED):
                sys.exit(f"表达式不支持 {type(node).__name__}：{text}")
            if isinstance(node, ast.Name):
                base = node.id.removeprefix("prev_")
                if base not in FEATURE_DOC:
                    sys.exit(f"未知变量 {node.id}，可用变量见 exprvars")
        self.code = compile(tree, "<expr>", "eval")

    def eval_at(self, df: pd.DataFrame, i: int) -> bool:
        """在第 i 行求值；所需指标尚未形成（NaN）时视为不成立。"""
        if i < 1:
            return False
        env: dict[str, float] = {}
        for k in FEATURE_DOC:
            env[k] = float(df[k].iloc[i])
            env["prev_" + k] = float(df[k].iloc[i - 1])
        try:
            val = eval(self.code, {"__builtins__": {}}, env)  # noqa: S307 已做 AST 白名单
        except ZeroDivisionError:
            return False
        if isinstance(val, float) and math.isnan(val):
            return False
        return bool(val)


def cmd_exprvars(a: argparse.Namespace) -> None:
    """列出条件表达式可用变量。"""
    print("条件表达式变量（加 prev_ 前缀取前一日值，例：macd>0 and prev_macd<=0）：")
    for k, v in FEATURE_DOC.items():
        print(f"  {k:<11} {v}")


# ---------------------------------------------------------------- 展示
def peers_line(state: dict[str, Any], vault: dict[str, Any], i: int | None = None) -> str:
    """关注指数在第 i 根 K 线（缺省当前）上的当日涨跌一行摘要。"""
    i = state["cursor"] - 1 if i is None else i
    parts = []
    for code in state["watch"]:
        rows = vault["peers"].get(code) or []
        if i < 1 or i >= len(rows) or rows[i] is None or rows[i - 1] is None:
            continue
        chg = rows[i][3] / rows[i - 1][3] - 1
        parts.append(f"{state['names'].get(code, code)} {chg:+.2%}")
    return ("同期：" + "  ".join(parts)) if parts else ""


def status_line(state: dict[str, Any], vault: dict[str, Any]) -> str:
    """账户与挂单状态摘要。"""
    c = state["cursor"]
    close = vault["bars"][c - 1][3]
    nav = state["cash"] + state["units"] * close
    bh = close / vault["bars"][state["hist"] - 1][3] - 1
    s = (
        f"[第 {day_no(state, c - 1)} 天收盘]  收盘 {close:.2f}  净值 {nav:,.0f}"
        f"（{nav / INIT_CASH - 1:+.2%}）  仓位 {weight(state, close):+.0%}  同期指数 {bh:+.2%}"
    )
    if state["units"]:
        s += f"  均价 {state['avg_cost']:.2f}"
    if state["stop"] or state["tp"]:
        s += f"  止损 {state['stop'] or '-'}  止盈 {state['tp'] or '-'}"
    o = state["pending"]
    if o:
        s += f"\n待执行订单：目标仓位 {o['target']:+.0%} @{o['fill']}"
        if o.get("limit"):
            s += f" {o['limit']}"
        if o.get("if_above") is not None:
            s += f"（条件：收盘 > {o['if_above']}）"
        if o.get("if_below") is not None:
            s += f"（条件：收盘 < {o['if_below']}）"
        if o.get("stop") or o.get("tp"):
            s += f"（成交后止损 {o.get('stop') or '-'}，止盈 {o.get('tp') or '-'}）"
    active = [r for r in state["rules"] if r["active"]]
    if active:
        s += "\n监控规则：" + "；".join(f"{r['name']}（{r['expr']}）" for r in active)
    return s


def show(state: dict[str, Any], vault: dict[str, Any], n: int) -> None:
    """打印最近 n 根 K 线、同期指数与账户状态，并刷新图表。"""
    df = features(state, vault).tail(n)
    print(f"\n{'天':>5} {'开':>9} {'高':>9} {'低':>9} {'收':>9} {'涨跌%':>7} {'量':>7} {'量比20':>6}")
    for _, r in df.iterrows():
        print(
            f"{int(r.day):>5} {r.open:>9.2f} {r.high:>9.2f} {r.low:>9.2f} {r.close:>9.2f} "
            f"{r.chg:>7.2f} {r.vol:>7.1f} {r.vol_ratio:>6.2f}"
        )
    print()
    pl = peers_line(state, vault)
    if pl:
        print(pl)
    print(status_line(state, vault))
    write_chart(state, vault)


def weekly_frame(state: dict[str, Any], vault: dict[str, Any]) -> pd.DataFrame:
    """把已放出的日线每 5 个交易日合成一根周线，并计算与日线同口径的指标。

    以练习第 1 天为一周的起点向前后对齐；最早不满 5 天的一组丢弃，最后一组可能还没走完。
    只用已放出的 K 线，不用真实日期。

    Returns:
        每周一行：week（练习周序号，第 1 周从练习第 1 天开始，历史周为 0 及负数）、first / last
        （首末练习日）、days（已走天数）、partial（是否未走完），以及 `features` 的全部指标列
        （均线等周期单位为周）。
    """
    c, h = state["cursor"], state["hist"]
    bars, vols = vault["bars"], vault["vol"]
    rows, meta = [], []
    # 第一组从下标 h % WEEK 开始：更早的不满一周的几根丢弃
    for g in range(-(h // WEEK), (c - 1 - h) // WEEK + 1):
        lo, hi = h + g * WEEK, min(h + (g + 1) * WEEK, c)
        seg = bars[lo:hi]
        rows.append([seg[0][0], max(b[1] for b in seg), min(b[2] for b in seg), seg[-1][3]])
        meta.append((g + 1, day_no(state, lo), day_no(state, hi - 1), hi - lo, sum(vols[lo:hi])))
    n = len(rows)
    df = features({"cursor": n, "hist": n}, {"bars": rows, "vol": [m[4] for m in meta]})
    df["week"] = [m[0] for m in meta]
    df["first"] = [m[1] for m in meta]
    df["last"] = [m[2] for m in meta]
    df["days"] = [m[3] for m in meta]
    df["partial"] = df["days"] < WEEK
    return df.drop(columns="day")


def show_weekly(state: dict[str, Any], vault: dict[str, Any], n: int) -> None:
    """打印最近 n 根周线与账户状态。"""
    df = weekly_frame(state, vault)
    print(
        f"\n{'周':>4} {'练习日':>9} {'开':>9} {'高':>9} {'低':>9} {'收':>9} {'涨跌%':>7}"
        f" {'周MA5':>9} {'周MA10':>9}"
    )
    for _, r in df.tail(n).iterrows():
        mark = "*" if r.partial else " "
        span = f"{int(r['first'])}~{int(r['last'])}"
        print(
            f"{int(r.week):>4}{mark}{span:>9} {r.open:>9.2f} {r.high:>9.2f} {r.low:>9.2f}"
            f" {r.close:>9.2f} {r.chg:>7.2f} {r.ma5:>9.2f} {r.ma10:>9.2f}"
        )
    r = df.iloc[-1]
    if r.partial:
        print(f"* 最后一周还没走完（已走 {int(r.days)}/{WEEK} 天），收盘为最新一天收盘")
    pos = [
        f"{k} 周均线{'上方' if r.close > r[f'ma{k}'] else '下方'}"
        for k in (5, 10, 20)
        if not math.isnan(r[f"ma{k}"])
    ]
    if pos:
        print("周线收盘位于 " + "、".join(pos))
    if not math.isnan(r.macd) and len(df) > 1:
        print(
            f"周 MACD  DIF {r.dif:.2f}  DEA {r.dea:.2f}  柱 {r.macd:.2f}（上一周 {df.macd.iloc[-2]:.2f}）"
        )
    print(f"周线按每 {WEEK} 个交易日合成（不按日历周），周期单位为周。\n")
    print(status_line(state, vault))


def cmd_show(a: argparse.Namespace) -> None:
    """显示最近 N 根 K 线（或周线）与状态。"""
    _, state, vault = load()
    if a.weekly:
        show_weekly(state, vault, a.n)
    else:
        show(state, vault, a.n)


def cmd_size(a: argparse.Namespace) -> None:
    """按单笔风险与止损距离反推目标仓位（只计算，不下单）。"""
    _, state, vault = load()
    close = cur_close(state, vault)
    entry = a.entry if a.entry is not None else close
    risk = parse_pct(a.risk)
    if a.stop == entry:
        sys.exit("止损价不能等于入场价")
    if a.stop > entry and not state["allow_short"]:
        sys.exit("本局不允许做空：止损价需低于入场价")
    w, dist, capped = size_for_risk(risk, entry, a.stop)
    atr = float(features(state, vault).iloc[-1].atr14)
    a_txt = f"，{abs(entry - a.stop) / atr:.1f} ATR" if not math.isnan(atr) else ""
    how = "指定" if a.entry is not None else "当前收盘"
    print(f"单笔风险 {risk:.2%}：入场 {entry:.2f}（{how}），止损 {a.stop}，距离 {dist:.2%}{a_txt}")
    if capped:
        print(f"按这个风险需要 {risk / dist:.0%} 仓位，超过满仓，按满仓计")
    print(f"→ 目标仓位 {w:+.0%}，若止损触发约亏净值 {abs(w) * dist:.2%}（未计跳空与成本）")
    print(f"下单时用 --target {w:.2f} --stop {a.stop}")


def cmd_ind(a: argparse.Namespace) -> None:
    """打印当前技术指标快照。"""
    p, state, vault = load()
    df = features(state, vault)
    r = df.iloc[-1]
    c = r.close
    print(f"【{state['name']}】第 {int(r.day)} 天 技术指标")
    for n in (5, 10, 20, 60, 120):
        ma = df[f"ma{n}"]
        if not math.isnan(ma.iloc[-1]):
            slope = ma.iloc[-1] / ma.iloc[-6] - 1 if len(ma) > 5 else float("nan")
            print(
                f"  MA{n:<3} {ma.iloc[-1]:9.2f}  收盘偏离 {c / ma.iloc[-1] - 1:+.2%}"
                f"  5日斜率 {slope:+.2%}"
            )
    print(
        f"  MACD  DIF {r.dif:.2f}  DEA {r.dea:.2f}  柱 {r.macd:.2f}（前一日 {df.macd.iloc[-2]:.2f}）"
        f"{'金叉区' if r.dif > r.dea else '死叉区'}  {'零轴上' if r.dif > 0 else '零轴下'}"
    )
    print(f"  RSI6 {r.rsi6:.1f}  RSI14 {r.rsi14:.1f}")
    print(f"  KDJ  K {r.k:.1f}  D {r.d:.1f}  J {r.j:.1f}")
    print(
        f"  BOLL 上 {r.boll_up:.2f} 中 {r.ma20:.2f} 下 {r.boll_low:.2f}"
        f"  %b {r.pctb:.2f}  带宽 {r.bandwidth:.2%}"
    )
    print(f"  ATR14 {r.atr14:.2f}（{r.atr14 / c:.2%}）")
    v5 = df.vol.iloc[-5:].mean() / df.vol.iloc[-25:-5].mean()
    print(f"  量能 当日/前20日均 {r.vol_ratio:.2f}  近5日/前20日 {v5:.2f}")
    for line in trend_volume_lines(df):
        print(line)
    rets = "  ".join(
        f"{n}日 {c / df.close.iloc[-1 - n] - 1:+.2%}" for n in (5, 20, 60) if len(df) > n
    )
    print("  区间涨跌 " + rets)
    for n in (60, 120):
        if len(df) >= n:
            hh, ll = df.high.iloc[-n:].max(), df.low.iloc[-n:].min()
            print(f"  {n}日 高 {hh:.2f} 低 {ll:.2f}  当前位于区间 {(c - ll) / (hh - ll):.0%}")
    print(f"  距可见区间最高点回撤 {c / df.close.max() - 1:+.2%}")
    pe = valuation(p, state, vault)
    print(f"  估值 PE 历史分位 {pe:.1f}%" if pe is not None else "  估值 该时段无估值数据")


# ---------------------------------------------------------------- 关键价位
FIB_RATIOS = (0.236, 0.382, 0.5, 0.618)
FIB_EXT = (1.272, 1.618)
# 波段点要求左右各 SWING_K 根 K 线内为极值；最后 SWING_K 根无法确认，不当作波段点
SWING_K = 3


def _swings(df: pd.DataFrame, start: int) -> tuple[list[int], list[int]]:
    """找 df 中下标不小于 start 的已确认波段高点、低点。

    Args:
        df: `features` 的结果（只含已放出的 K 线）。
        start: 起始行下标。

    Returns:
        (波段高点下标列表, 波段低点下标列表)，均升序；相邻并列极值只保留第一个。
    """
    hi, lo = df["high"].to_numpy(), df["low"].to_numpy()
    highs: list[int] = []
    lows: list[int] = []
    for i in range(max(start, SWING_K), len(df) - SWING_K):
        w = slice(i - SWING_K, i + SWING_K + 1)
        dup_hi = bool(highs) and highs[-1] >= i - SWING_K and hi[highs[-1]] == hi[i]
        dup_lo = bool(lows) and lows[-1] >= i - SWING_K and lo[lows[-1]] == lo[i]
        if hi[i] == hi[w].max() and not dup_hi:
            highs.append(i)
        if lo[i] == lo[w].min() and not dup_lo:
            lows.append(i)
    return highs, lows


class DayLabel:
    """关键价位输出中 K 线位置的写法：练习用"第 N 天"（日期隐藏）。

    模拟盘用日期，见 `paper.DateLabel`。
    """

    def __init__(self, days: Any) -> None:
        """Args: days: 按行下标排列的练习日编号。"""
        self.days = list(days)

    def tag(self, i: int) -> str:
        """紧凑写法，用作价位名称前缀。"""
        return f"第{self.days[i]}天"

    def wide(self, i: int, width: int = 0) -> str:
        """带空格的写法，width 为编号右对齐宽度。"""
        return f"第 {self.days[i]:>{width}} 天"

    def span(self, i: int, j: int) -> str:
        """两根 K 线之间的区间写法。"""
        return f"第{self.days[i]}→{self.days[j]}天"


def _leg_levels(
    df: pd.DataFrame,
    i_from: int,
    i_to: int,
    up: bool,
    tag: str,
    label: DayLabel,
    dp: int = 2,
) -> tuple[str, float, list[tuple[str, float]], list[tuple[str, float]]]:
    """一段行情（i_from 极值 → i_to 极值）的斐波那契回撤与延伸位。

    Args:
        df: 指标表。
        i_from: 段起点下标（上涨段为低点，下跌段为高点）。
        i_to: 段终点下标。
        up: 是否上涨段。
        tag: 段名称，用于标注价位来源。
        label: K 线位置写法。
        dp: 价格显示的小数位数。

    Returns:
        (段描述, 段终点价, 回撤位列表, 延伸位列表)，列表元素为 (名称, 价位)。
    """
    if up:
        a, b = float(df["low"].iloc[i_from]), float(df["high"].iloc[i_to])
    else:
        a, b = float(df["high"].iloc[i_from]), float(df["low"].iloc[i_to])
    rng = b - a
    desc = (
        f"{tag}：{label.wide(i_from)} {a:.{dp}f} → {label.wide(i_to)} {b:.{dp}f}"
        f"（{'上涨' if up else '下跌'} {abs(rng):.{dp}f} 点，{b / a - 1:+.2%}）"
    )
    retr = [(f"{tag}回撤{r:.1%}", b - r * rng) for r in FIB_RATIOS]
    ext = [(f"{tag}延伸{r}", a + r * rng) for r in FIB_EXT]
    return desc, b, retr, ext


def _zones(
    cands: list[tuple[str, float]], atr: float, dp: int = 2
) -> list[tuple[float, float, list[str]]]:
    """把相距不超过 0.5 ATR、总宽不超过 1 ATR 的价位合并成区间（dp 为价格小数位数）。

    Returns:
        [(区间下沿, 区间上沿, 成员说明)]，按价格升序。
    """
    zones: list[tuple[float, float, list[str]]] = []
    for name, v in sorted(cands, key=lambda x: x[1]):
        if zones and v - zones[-1][1] <= 0.5 * atr and v - zones[-1][0] <= atr:
            lo, _, mem = zones[-1]
            zones[-1] = (lo, v, mem + [f"{name} {v:.{dp}f}"])
        else:
            zones.append((v, v, [f"{name} {v:.{dp}f}"]))
    return zones


def cmd_levels(a: argparse.Namespace) -> None:
    """计算支撑/阻力区间与止损候选价位，只用已放出的 K 线。"""
    p, state, vault = load()
    df = features(state, vault)
    open_idx = None
    if state["units"] and state.get("pos_open_day") is not None:
        open_idx = int((df["day"] < state["pos_open_day"]).sum())
    pos = {
        "units": state["units"],
        "avg_cost": state.get("avg_cost"),
        "stop": state["stop"],
        "open_idx": open_idx,
    }
    title = f"【{state['name']}】第 {int(df['day'].iloc[-1])} 天"
    levels_report(df, title, a.lookback, a.zones, a.entry, pos, DayLabel(df["day"]))


def levels_report(
    df: pd.DataFrame,
    title: str,
    lookback: int,
    n_zones: int,
    entry: float | None,
    pos: dict[str, Any],
    label: DayLabel,
    dp: int = 2,
) -> None:
    """打印支撑/阻力合成区间与止损候选价位。

    Args:
        df: `features` 的结果，只含已可见的 K 线。
        title: 标题前缀（标的与当前位置）。
        lookback: 回看根数。
        n_zones: 上下方各展示的合成区间数。
        entry: 计划入场价，可为 None。
        pos: 持仓信息：units（数量，空头为负）、avg_cost、stop、open_idx（开仓所在行下标）。
        label: K 线位置写法。
        dp: 价格显示的小数位数。
    """
    r = df.iloc[-1]
    c, atr = float(r.close), float(r.atr14)
    if math.isnan(atr):
        sys.exit("ATR14 尚未形成，无法计算")
    start = max(0, len(df) - lookback)

    def dist(v: float) -> str:
        """价位相对收盘的距离（百分比与 ATR 倍数）。"""
        return f"{v / c - 1:+.2%}（{(v - c) / atr:+.1f} ATR）"

    print(
        f"{title} 关键价位  收盘 {c:.{dp}f}"
        f"  ATR14 {atr:.{dp}f}（{atr / c:.2%}）  回看 {len(df) - start} 根"
    )
    cands: list[tuple[str, float]] = []

    print("\n均线与布林")
    for name, v in (
        ("MA10", r.ma10), ("MA20/布林中轨", r.ma20), ("MA60", r.ma60),
        ("布林上轨", r.boll_up), ("布林下轨", r.boll_low),
    ):  # fmt: skip
        if not math.isnan(v):
            cands.append((name, float(v)))
            print(f"  {name:<12} {v:9.{dp}f}  {dist(float(v))}")

    highs, lows = _swings(df, start)
    win = df.iloc[start:]
    i_hh, i_ll = int(win["high"].idxmax()), int(win["low"].idxmin())
    print("\n波段高低点（左右各 3 根内为极值，最近 3 根不判定）")
    for i in highs[-5:]:
        cands.append((f"{label.tag(i)}高点", float(df.high.iloc[i])))
        v = float(df.high.iloc[i])
        print(f"  高点 {label.wide(i, 4)} {v:9.{dp}f}  {dist(v)}")
    for i in lows[-5:]:
        cands.append((f"{label.tag(i)}低点", float(df.low.iloc[i])))
        v = float(df.low.iloc[i])
        print(f"  低点 {label.wide(i, 4)} {v:9.{dp}f}  {dist(v)}")
    print(
        f"  回看区间最高 {label.wide(i_hh)} {df.high.iloc[i_hh]:.{dp}f}，"
        f"最低 {label.wide(i_ll)} {df.low.iloc[i_ll]:.{dp}f}"
    )
    if i_hh not in highs:
        cands.append(("区间最高", float(df.high.iloc[i_hh])))
    if i_ll not in lows:
        cands.append(("区间最低", float(df.low.iloc[i_ll])))

    print("\n斐波那契回撤与延伸")
    # 主段：回看区间最低与最高之间；近段：最后一个已确认波段点到之后的极值
    legs = [(min(i_hh, i_ll), max(i_hh, i_ll), i_ll < i_hh, "主段")]
    pivots = sorted([(i, True) for i in lows] + [(i, False) for i in highs])
    if pivots:
        i0, from_low = pivots[-1]
        seg = df.iloc[i0 + 1 :]
        if len(seg):
            i1 = int(seg["high"].idxmax()) if from_low else int(seg["low"].idxmin())
            if (i0, i1) != legs[0][:2]:
                legs.append((i0, i1, from_low, "近段"))
    for i_from, i_to, up, tag in legs:
        desc, end, retr, ext = _leg_levels(df, i_from, i_to, up, tag, label, dp)
        print(f"  {desc}")
        print("    " + "  ".join(f"{n.removeprefix(tag)} {v:.{dp}f}" for n, v in retr + ext))
        cands += retr
        # 延伸位只在价格接近段终点时有意义，避免远处的投影挤进合成区间
        if abs(c - end) <= 3 * atr:
            cands += ext

    hi_arr, lo_arr = df["high"].to_numpy(), df["low"].to_numpy()
    pulls = []
    for h1, h2 in zip(highs, highs[1:] + [len(df)]):
        if h2 - h1 < 2:
            continue
        j = h1 + 1 + int(lo_arr[h1 + 1 : h2].argmin())
        depth = lo_arr[j] / hi_arr[h1] - 1
        if -depth * c >= atr:
            pulls.append((h1, j, depth))
    if pulls:
        print("\n回看区间内的回调深度（波段高点 → 之后最低点）")
        print("  " + "  ".join(f"{d:+.2%}（{label.span(h, j)}）" for h, j, d in pulls))
        top = float(df.high.iloc[i_hh])
        for h, j, d in pulls[-3:]:
            cands.append((f"按{d:.1%}回调测算", top * (1 + d)))
        proj = "  ".join(f"{top * (1 + d):.{dp}f}" for _, _, d in pulls[-3:])
        print(f"  从区间最高 {top:.{dp}f} 按同样幅度回调：{proj}")

    zones = _zones(cands, atr, dp)
    sup = [z for z in zones if z[1] < c][::-1][:n_zones]
    res = [z for z in zones if z[0] > c][:n_zones]
    here = [z for z in zones if z[0] <= c <= z[1]]
    print("\n合成区间（相距 ≤0.5 ATR 的价位合并，区间宽 ≤1 ATR）")
    for label, zs in (("阻力", res[::-1]), ("所在", here), ("支撑", sup)):
        for lo, hi, mem in zs:
            span = f"{lo:.{dp}f}" if lo == hi else f"{lo:.{dp}f}–{hi:.{dp}f}"
            print(f"  {label} {span:<17} {dist(hi if label == '支撑' else lo)}  ← {'；'.join(mem)}")
    if not res:
        print("  上方没有历史价位（处在回看区间新高），阻力只能参考延伸位等投影")

    units = pos["units"]
    sgn = -1 if units < 0 else 1
    refs = [("收盘", c)]
    if entry:
        refs.append(("入场价", entry))
    if units and pos.get("avg_cost"):
        refs.append(("持仓均价", float(pos["avg_cost"])))
    print(f"\n止损候选（{'空头在上方' if sgn < 0 else '多头在下方'}）")
    for name, ref in refs:
        stops = "  ".join(f"{k}ATR {ref - sgn * k * atr:.{dp}f}" for k in (1.5, 2, 3))
        print(f"  {name} {ref:.{dp}f} − k×ATR：{stops}")
    if units and pos.get("open_idx") is not None:
        held = df.iloc[pos["open_idx"] :]
        ext = float(held["high"].max()) if sgn > 0 else float(held["low"].min())
        ch = ext - sgn * 3 * atr
        side = "最高" if sgn > 0 else "最低"
        op = "−" if sgn > 0 else "+"
        print(f"  吊灯止损（持仓以来{side} {ext:.{dp}f} {op} 3ATR）{ch:.{dp}f}  {dist(ch)}")
    if pos.get("stop"):
        print(f"  当前止损 {pos['stop']:.{dp}f}  {dist(float(pos['stop']))}")
    for lo, hi, _ in (sup if sgn > 0 else res)[:2]:
        edge = lo if sgn > 0 else hi
        span = f"{lo:.{dp}f}" if lo == hi else f"{lo:.{dp}f}–{hi:.{dp}f}"
        print(
            f"  结构参考：{'支撑' if sgn > 0 else '阻力'}区 {span} 外侧 0.5ATR → "
            f"{edge - sgn * 0.5 * atr:.{dp}f}  {dist(edge - sgn * 0.5 * atr)}"
        )


def valuation(p: Path, state: dict[str, Any], vault: dict[str, Any]) -> float | None:
    """当日或之前最近一个 PE 历史分位；首次调用时缓存整窗估值到 vault。"""
    if vault.get("pe") is None:
        rows = (
            db()
            .execute(
                "select trade_date, pe_percentile from index_valuation "
                "where index_code=%s and trade_date between %s and %s",
                (state["code"], vault["dates"][0], vault["dates"][-1]),
            )
            .fetchall()
        )
        m = {d.isoformat(): v for d, v in rows}
        vault["pe"] = [m.get(d) for d in vault["dates"]]
        save(p, state, vault)
    vals = [v for v in vault["pe"][: state["cursor"]] if v is not None]
    return vals[-1] if vals else None


def cmd_list(a: argparse.Namespace) -> None:
    """列出全部可用指数。"""
    names = load()[1]["names"] if CURRENT.exists() else {}
    names = names or index_names(db())
    for k, v in names.items():
        print(f"  {k}  {v}")


def cmd_peer(a: argparse.Namespace) -> None:
    """查看同期其他指数（归一化），并加入每日关注与图表。"""
    p, state, vault = load()
    names = state["names"]
    c = state["cursor"]
    main = pd.Series([b[3] for b in vault["bars"][:c]])
    conn = None
    for code in [x.strip() for x in a.codes.split(",") if x.strip()]:
        if code not in names:
            print(f"{code}：未知指数代码")
            continue
        if code not in vault["peers"]:
            conn = conn or db()
            vault["peers"][code] = peer_rows(conn, code, vault["dates"])
        if not full_peer(vault, code, c):
            print(f"{names[code]}（{code}）：该时段数据不完整，无法提供")
            continue
        cl = pd.Series([r[3] for r in vault["peers"][code][:c]])
        nm = cl / cl.iloc[0] * PRICE_BASE
        ma20 = cl.rolling(20).mean().iloc[-1]
        print(
            f"【{names[code]}（{code}）】归一化收盘 {nm.iloc[-1]:.2f}"
            f"  相对 MA20 {cl.iloc[-1] / ma20 - 1:+.2%}  距可见最高 {cl.iloc[-1] / cl.max() - 1:+.2%}"
        )
        print(
            "   "
            + "  ".join(
                f"{n}日 {cl.iloc[-1] / cl.iloc[-1 - n] - 1:+.2%}"
                f"（主 {main.iloc[-1] / main.iloc[-1 - n] - 1:+.2%}）"
                for n in (1, 5, 20, 60)
                if c > n
            )
        )
        for lst in (state["peers_seen"], state["watch"]):
            if code not in lst:
                lst.append(code)
    save(p, state, vault)
    write_chart(state, vault)


def cmd_watch(a: argparse.Namespace) -> None:
    """设置每日自动附带的同期指数列表。"""
    p, state, vault = load()
    codes = [x.strip() for x in a.codes.split(",") if x.strip()]
    conn = None
    keep = []
    for code in codes:
        if code not in state["names"]:
            print(f"{code}：未知指数代码")
            continue
        if code not in vault["peers"]:
            conn = conn or db()
            vault["peers"][code] = peer_rows(conn, code, vault["dates"])
        if full_peer(vault, code, state["cursor"]):
            keep.append(code)
        else:
            print(f"{state['names'][code]}：该时段数据不完整，不加入")
    state["watch"] = keep
    save(p, state, vault)
    print("每日关注：" + "、".join(state["names"][c] for c in keep))


# ---------------------------------------------------------------- 交易计划
def parse_pct(text: str, flag: str = "--risk") -> float:
    """解析百分数参数：`1` 或 `1%` 都表示 1%，返回小数。

    Args:
        text: 命令行输入。
        flag: 参数名，用于报错。

    Raises:
        SystemExit: 不是数字或不在 (0, 100] 之间。
    """
    try:
        v = float(text.strip().rstrip("%")) / 100
    except ValueError:
        sys.exit(f"{flag} 需要百分数，如 1 或 1%：{text}")
    if not 0 < v <= 1:
        sys.exit(f"{flag} 需在 0 到 100 之间（单位 %）")
    return v


def size_for_risk(
    risk: float, entry: float, stop: float, cap: float = 1.0
) -> tuple[float, float, bool]:
    """按单笔风险与止损距离反推目标仓位。

    Args:
        risk: 止损触发时愿意亏掉的净值比例，如 0.01。
        entry: 计划入场价。
        stop: 止损价；低于入场价为多头，高于入场价为空头。
        cap: 仓位绝对值上限。

    Returns:
        (目标仓位（负数为空头，向零取整到 1%）, 止损距离占入场价比例, 是否被上限截断)。
    """
    dist = abs(entry - stop) / entry
    need = risk / dist
    w = math.floor(min(need, cap) * 100 + 1e-9) / 100
    return (w if stop < entry else -w), dist, need > cap


def trade_plan(w: float, ref: float, stop: float | None, tp: float | None) -> dict[str, Any]:
    """按参考价计算持仓计划的止损距离、单笔风险与盈亏比。

    Args:
        w: 仓位比例（负数为空头）。
        ref: 参考价（计划入场价或成交价）。
        stop: 止损价；None 表示没有止损。
        tp: 止盈价；None 表示没有目标。

    Returns:
        {"ref", "stop", "tp", "dist", "risk", "rr"}：dist 为止损距离占参考价比例（止损在盈利一侧时
        为负）；risk 为止损触发时约亏净值比例；rr 为盈亏比。算不出的项为 None。
    """
    side = 1 if w > 0 else -1
    dist = side * (ref - stop) / ref if stop else None
    ok = dist is not None and dist > 0
    rr = side * (tp - ref) / (side * (ref - stop)) if ok and tp else None
    return {
        "ref": round(ref, 4),
        "stop": stop,
        "tp": tp,
        "dist": dist,
        "risk": abs(w) * dist if ok else None,
        "rr": rr,
    }


def plan_text(plan: dict[str, Any], atr: float | None = None, dp: int = 2) -> str:
    """交易计划的一句话描述（止损距离、止损触发时的亏损、盈亏比）。"""
    s, stop, tp, dist = "", plan["stop"], plan["tp"], plan["dist"]
    if stop is None:
        s = "没有止损，单笔亏损没有上限"
    elif dist is None or dist <= 0:
        s = f"止损 {stop} 在参考价的盈利一侧，成交后会立即触发"
    else:
        a = f"，{dist * plan['ref'] / atr:.1f} ATR" if atr and not math.isnan(atr) else ""
        s = f"止损 {stop}（距 {dist:.2%}{a}），若触发约亏净值 {plan['risk']:.2%}"
    if tp is None:
        s += "；没有止盈目标，算不出盈亏比"
    elif plan["rr"] is not None:
        low = f"（低于 {RR_REF:g}:1）" if plan["rr"] < RR_REF else ""
        s += f"；止盈 {tp}，盈亏比 {plan['rr']:.1f}:1{low}"
    return s + "（未计跳空与成本）"


def pyramid_flags(
    side: int,
    price: float,
    avg_cost: float,
    size: float,
    layers: list[dict[str, Any]],
    stop: float | None,
) -> list[str]:
    """检查一次加仓是否违反金字塔加仓纪律。

    Args:
        side: 持仓方向，1 多头 / -1 空头。
        price: 加仓成交价。
        avg_cost: 加仓前的持仓均价。
        size: 本次加仓规模，与 layers 中的 size 同口径（仓位比例或金额）。
        layers: 本轮持仓此前各层 {"size", "stop"}，第一层为建仓；为空时不检查倒金字塔。
        stop: 加仓后生效的止损价。

    Returns:
        违反的项：亏损加仓（加仓价比均价差）、倒金字塔（本层比上一层大）、
        止损未跟进（没有止损，或止损没有比上一层更靠近盈利方向）。
    """
    flags = []
    if side * (price - avg_cost) < 0:
        flags.append("亏损加仓")
    if layers and size > layers[-1]["size"] * (1 + 1e-6):
        flags.append("倒金字塔")
    prev = layers[-1]["stop"] if layers else None
    if stop is None or (prev is not None and side * (stop - prev) <= 0):
        flags.append("止损未跟进")
    return flags


def after_fill(state: dict[str, Any], t: dict[str, Any], old_units: float, old_avg: float) -> str:
    """挂单成交、随单止损止盈生效后的计划复核。

    新开仓（含反手）记录初始止损止盈与建仓层；加仓检查金字塔纪律，违反项写入成交记录 flags；
    持仓有止损时按成交价重算止损距离、单笔风险与盈亏比。

    Args:
        state: 会话状态（原地修改）。
        t: `trade_to` 返回的成交记录。
        old_units: 成交前的持仓数量。
        old_avg: 成交前的持仓均价。

    Returns:
        追加到成交事件后的说明（以分号开头），没有时为空串。
    """
    new = state["units"]
    if new == 0:
        return ""
    side = 1 if new > 0 else -1
    notes: list[str] = []
    if old_units == 0 or np.sign(old_units) != side:
        state["entry_plan"] = {
            "day": t["day"],
            "price": t["price"],
            "units": abs(new),
            "stop": state["stop"],
            "tp": state["tp"],
        }
        state["layers"] = [{"size": abs(t["to_w"]), "stop": state["stop"]}]
    elif abs(new) > abs(old_units):
        size = abs(t["to_w"] - t["from_w"])
        layers = state.setdefault("layers", [])
        flags = pyramid_flags(side, t["price"], old_avg, size, layers, state["stop"])
        layers.append({"size": size, "stop": state["stop"]})
        if flags:
            t["flags"] = flags
            notes.append("加仓提示：" + "、".join(flags))
    if state["stop"]:
        plan = trade_plan(t["to_w"], t["price"], state["stop"], state["tp"])
        notes.append("按成交价 " + plan_text(plan))
    return "".join(f"；{n}" for n in notes)


# ---------------------------------------------------------------- 交易
def trade_to(state: dict[str, Any], target_w: float, price: float, day: int, reason: str) -> dict | None:
    """按价格把仓位调到目标比例，扣成本，维护均价、已实现盈亏与完整回合。

    仓位清零或反手时清除旧止损止盈。

    Args:
        state: 会话状态（原地修改）。
        target_w: 目标仓位比例，负数为空头。
        price: 成交价（归一化）。
        day: 练习日编号。
        reason: 成交原因。

    Returns:
        成交记录；变动不足 1 元时返回 None。
    """
    nav = state["cash"] + state["units"] * price
    diff = target_w * nav / price - state["units"]
    if abs(diff * price) < 1:
        return None
    cost = abs(diff) * price * (COMMISSION + SLIPPAGE)
    old = state["units"]
    new = old + diff
    if abs(new) < 1e-9:
        new = 0.0
    closing = old != 0 and (new == 0 or np.sign(new) != np.sign(old))
    opening = new != 0 and (old == 0 or np.sign(new) != np.sign(old))
    if old != 0 and np.sign(diff) != np.sign(old):
        closed = min(abs(diff), abs(old)) * np.sign(old)
        pnl = closed * (price - state["avg_cost"])
        state["realized"] += pnl
        state["_rt_pnl"] = state.get("_rt_pnl", 0.0) + pnl
    state["_rt_cost"] = state.get("_rt_cost", 0.0) + cost
    state["cash"] -= diff * price + cost
    state["costs"] += cost
    if closing:
        # 先结清旧回合（含开平仓成本），再处理反手后的新仓位
        pnl = state.get("_rt_pnl", 0.0) - state["_rt_cost"]
        ep = state.get("entry_plan") or {}
        init_risk = ep["units"] * abs(ep["price"] - ep["stop"]) if ep.get("stop") else 0.0
        state["roundtrips"].append({
            "open_day": state["pos_open_day"],
            "close_day": day,
            "side": "long" if old > 0 else "short",
            "avg_cost": round(state["avg_cost"], 2),
            "exit": round(price, 2),
            "exit_reason": reason,
            "stop_at_exit": state["stop"],
            "pnl": pnl,
            "entry": ep.get("price"),
            "init_stop": ep.get("stop"),
            "init_tp": ep.get("tp"),
            "r_mult": round(pnl / init_risk, 2) if init_risk else None,
        })  # fmt: skip
        state["stop"] = state["tp"] = None
        state["pos_open_day"] = None
        state["entry_plan"] = None
        state["layers"] = []
        state["_rt_pnl"] = state["_rt_cost"] = 0.0
    if opening:
        state["avg_cost"] = price
        state["pos_open_day"] = day
    elif abs(new) > abs(old):
        state["avg_cost"] = (old * state["avg_cost"] + diff * price) / new
    state["units"] = new
    t = {
        "day": day,
        "price": round(price, 2),
        "from_w": round(old * price / nav, 4),
        "to_w": round(target_w, 4),
        "cost": round(cost, 2),
        "reason": reason,
    }
    state["trades"].append(t)
    return t


def cmd_order(a: argparse.Namespace) -> None:
    """记录一次决策：观点、置信度、可选订单与止损止盈。"""
    p, state, vault = load()
    if state["finished"]:
        sys.exit("本局已结束")
    close = cur_close(state, vault)
    cur_w = weight(state, close)
    target = cur_w if a.target is None else a.target
    lo = -1.0 if state["allow_short"] else 0.0
    if not lo <= target <= 1.0:
        sys.exit(f"目标仓位需在 [{lo}, 1] 之间")
    if a.fill == "limit" and a.limit is None:
        sys.exit("限价单需要 --limit 价格")
    if (a.if_close_above is not None or a.if_close_below is not None) and a.fill != "close":
        sys.exit("收盘条件只适用于 --fill close")
    new_stop = None if a.stop in (None, "none") else float(a.stop)
    new_tp = None if a.tp in (None, "none") else float(a.tp)
    side = np.sign(round(target, 6))
    for v, nm in ((new_stop, "止损"), (new_tp, "止盈")):
        if v is not None and side != 0:
            wrong = (v >= close) if (nm == "止损") == (side > 0) else (v <= close)
            if wrong:
                sys.exit(f"{nm}价 {v} 相对当前收盘 {close:.2f} 方向不对")
    day = day_no(state, state["cursor"] - 1)
    order = None
    if a.target is not None and abs(target - cur_w) > 1e-6:
        order = {
            "target": target,
            "fill": a.fill,
            "limit": a.limit,
            "valid": a.valid,
            "placed_day": day,
            "if_above": a.if_close_above,
            "if_below": a.if_close_below,
        }
        state["pending"] = order
    elif a.target is not None:
        state["pending"] = None
    if order and side != np.sign(round(cur_w, 6)):
        # 新开仓 / 反手：止损止盈随订单成交后生效，旧仓位的止损保持到成交
        order["stop"], order["tp"] = a.stop, a.tp
        plan_stop, plan_tp = new_stop, new_tp
    else:
        if a.stop is not None:
            state["stop"] = new_stop
        if a.tp is not None:
            state["tp"] = new_tp
        plan_stop, plan_tp = state["stop"], state["tp"]
    plan = None
    if side != 0:
        ref = a.limit if order and a.fill == "limit" else close
        plan = trade_plan(target, ref, plan_stop, plan_tp)
    state["decisions"].append({
        "day": day,
        "close": close,
        "weight_before": round(cur_w, 4),
        "target": None if order is None else target,
        "fill": None if order is None else a.fill,
        "limit": a.limit if order else None,
        "cond": a.if_close_above if a.if_close_above is not None else a.if_close_below,
        "stop": a.stop if a.stop is not None else state["stop"],
        "tp": a.tp if a.tp is not None else state["tp"],
        "view": a.view,
        "conf": a.conf,
        "note": a.note,
        "plan": plan,
    })  # fmt: skip
    save(p, state)
    print("已记录。" + status_line(state, vault))
    if plan:
        how = "限价" if order and a.fill == "limit" else "当前收盘"
        atr = float(features(state, vault).iloc[-1].atr14)
        print(
            f"交易计划（参考价 {plan['ref']:.2f} {how}，仓位 {target:+.0%}）：{plan_text(plan, atr)}"
        )


def cmd_rule(a: argparse.Namespace) -> None:
    """添加 / 列出 / 停用监控规则（如转多条件），触发时快进会停下。"""
    p, state, vault = load()
    if a.action != "list" and state["finished"]:
        sys.exit("本局已结束")
    if a.action == "add":
        if not a.name or not a.expr:
            sys.exit("rule add 需要 --name 与 --expr")
        Expr(a.expr)
        state["rules"].append({
            "name": a.name,
            "expr": a.expr,
            "created_day": day_no(state, state["cursor"] - 1),
            "active": True,
            "triggers": [],
        })  # fmt: skip
        print(f"已添加规则「{a.name}」：{a.expr}")
    elif a.action == "off":
        for r in state["rules"]:
            if r["name"] == a.name:
                r["active"] = False
        print(f"已停用规则「{a.name}」")
    for r in state["rules"]:
        flag = "监控中" if r["active"] else "已停用"
        trig = "、".join(map(str, r["triggers"])) or "无"
        print(f"  [{flag}] {r['name']}：{r['expr']}（第 {r['created_day']} 天设，触发日 {trig}）")
    save(p, state)


def step(state: dict[str, Any], vault: dict[str, Any]) -> list[str]:
    """推进一天：开盘单 → 限价单 → 止损止盈 → 尾盘单，最后按收盘记净值。

    Returns:
        当日发生的成交 / 触发事件文字。
    """
    i = state["cursor"]
    o, h, low, c = vault["bars"][i]
    day = day_no(state, i)
    ev: list[str] = []
    od = state["pending"]

    def fill_pending(price: float, why: str) -> None:
        """成交挂单，让随单止损止盈生效，并复核交易计划。"""
        old_units, old_avg = state["units"], state["avg_cost"]
        t = trade_to(state, od["target"], price, day, why)
        state["pending"] = None
        if od.get("stop") is not None:
            state["stop"] = None if od["stop"] == "none" else float(od["stop"])
        if od.get("tp") is not None:
            state["tp"] = None if od["tp"] == "none" else float(od["tp"])
        if t:
            ev.append(
                f"成交：{why} @ {price:.2f}，仓位 {t['from_w']:+.0%} → {t['to_w']:+.0%}"
                + after_fill(state, t, old_units, old_avg)
            )

    if od and od["fill"] == "open":
        fill_pending(o, "开盘市价")
    elif od and od["fill"] == "limit":
        cur_w = weight(state, o)
        lim = od["limit"]
        if od["target"] > cur_w and low <= lim:
            fill_pending(min(o, lim), "限价买入")
        elif od["target"] < cur_w and h >= lim:
            fill_pending(max(o, lim), "限价卖出")
        else:
            od["valid"] -= 1
            if od["valid"] <= 0:
                state["pending"] = None
                ev.append(f"限价单 {lim} 未成交，已失效")
    u = state["units"]
    stopped = False
    if u > 0 and state["stop"] and low <= state["stop"]:
        px = min(o, state["stop"])
        trade_to(state, 0.0, px, day, "止损")
        ev.append(f"触发止损 @ {px:.2f}，已清仓")
        stopped = True
    elif u > 0 and state["tp"] and h >= state["tp"]:
        px = max(o, state["tp"])
        trade_to(state, 0.0, px, day, "止盈")
        ev.append(f"触发止盈 @ {px:.2f}，已清仓")
        stopped = True
    elif u < 0 and state["stop"] and h >= state["stop"]:
        px = max(o, state["stop"])
        trade_to(state, 0.0, px, day, "止损")
        ev.append(f"触发空单止损 @ {px:.2f}，已平仓")
        stopped = True
    elif u < 0 and state["tp"] and low <= state["tp"]:
        px = min(o, state["tp"])
        trade_to(state, 0.0, px, day, "止盈")
        ev.append(f"触发空单止盈 @ {px:.2f}，已平仓")
        stopped = True
    od = state["pending"]
    if od and od["fill"] == "close":
        ca, cb = od.get("if_above"), od.get("if_below")
        if stopped:
            state["pending"] = None
            ev.append("当日已触发止损/止盈，尾盘订单取消")
        elif (ca is not None and c <= ca) or (cb is not None and c >= cb):
            state["pending"] = None
            cond = f"> {ca}" if ca is not None else f"< {cb}"
            ev.append(f"收盘 {c:.2f} 未满足条件（{cond}），尾盘订单取消")
        else:
            fill_pending(c, "收盘价" + ("（条件满足）" if ca is not None or cb is not None else ""))
    state["cursor"] = i + 1
    nav = state["cash"] + state["units"] * c
    state["nav"].append([day, round(nav, 2), round(weight(state, c), 4), c])
    state["events"].extend({"day": day, "msg": m} for m in ev)
    return ev


def finish(state: dict[str, Any], vault: dict[str, Any], reason: str) -> None:
    """按当前收盘平仓并结束本局。"""
    close = cur_close(state, vault)
    if state["units"]:
        trade_to(state, 0.0, close, day_no(state, state["cursor"] - 1), reason)
    state["nav"][-1][1] = round(state["cash"], 2)
    state["nav"][-1][2] = 0.0
    state["pending"] = None
    state["finished"] = True


def cmd_next(a: argparse.Namespace) -> None:
    """推进 N 天或直到条件成立；遇成交、规则触发或练习期结束提前停下。"""
    p, state, vault = load()
    if state["finished"]:
        sys.exit("本局已结束，运行 report 查看报告")
    until = Expr(a.until) if a.until else None
    limit = a.n if a.n is not None else (len(vault["bars"]) if until else 1)
    rows: list[str] = []
    stop_msg = ""
    for _ in range(limit):
        if state["cursor"] >= len(vault["bars"]):
            break
        ev = step(state, vault)
        df = features(state, vault)
        r = df.iloc[-1]
        rows.append(
            f"{int(r.day):>4} {r.open:>8.2f} {r.high:>8.2f} {r.low:>8.2f} {r.close:>8.2f}"
            f" {r.chg:>6.2f}% 量比{r.vol_ratio:>5.2f}  {peers_line(state, vault)}"
        )
        hit = []
        for rule in state["rules"]:
            if rule["active"] and Expr(rule["expr"]).eval_at(df, len(df) - 1):
                rule["triggers"].append(int(r.day))
                hit.append(f"规则「{rule['name']}」触发（{rule['expr']}）")
        msgs = ev + hit
        if until and until.eval_at(df, len(df) - 1):
            msgs.append(f"条件成立：{until.text}")
        if msgs:
            stop_msg = f"第 {int(r.day)} 天：" + "；".join(msgs)
            break
    if rows:
        print(f"{'天':>4} {'开':>8} {'高':>8} {'低':>8} {'收':>8} {'涨跌':>7}")
        print("\n".join(rows))
    if stop_msg:
        print(stop_msg)
    elif until:
        print(f"条件未成立：{until.text}")
    if state["cursor"] >= len(vault["bars"]):
        finish(state, vault, "到期平仓")
        print("练习期已到，按最后收盘价平仓。运行 report 查看报告。")
    save(p, state)
    print()
    print(status_line(state, vault))
    write_chart(state, vault)


def cmd_end(a: argparse.Namespace) -> None:
    """主动以当前收盘价平仓结束本局。"""
    p, state, vault = load()
    if not state["finished"]:
        finish(state, vault, "主动平仓结束")
        save(p, state)
    print("本局已结束。运行 report 查看完整报告。")


# ---------------------------------------------------------------- 报告
def _counterfactual(state: dict[str, Any], vault: dict[str, Any], rt: dict[str, Any]) -> str | None:
    """主动离场的回合：假如继续持有、只按离场时的止损执行，结果如何。"""
    stop = rt.get("stop_at_exit")
    h, last = state["hist"], state["cursor"] - 1
    passive = ("止损", "止盈", "到期平仓", "主动平仓结束")
    if not stop or rt.get("exit_reason") in passive or "avg_cost" not in rt:
        return None
    if rt["close_day"] >= day_no(state, last):
        return None
    long = rt["side"] == "long"
    alt, alt_day = vault["bars"][last][3], day_no(state, last)
    for i in range(rt["close_day"] + h, last + 1):
        o, hi, lo, _ = vault["bars"][i]
        if long and lo <= stop:
            alt, alt_day = min(o, stop), day_no(state, i)
            break
        if not long and hi >= stop:
            alt, alt_day = max(o, stop), day_no(state, i)
            break
    sgn = 1 if long else -1
    act = sgn * (rt["exit"] / rt["avg_cost"] - 1)
    cf = sgn * (alt / rt["avg_cost"] - 1)
    how = "触发止损" if alt_day != day_no(state, last) or alt != vault["bars"][last][3] else "持有到期"
    return (
        f"第 {rt['open_day']}~{rt['close_day']} 天回合：实际第 {rt['close_day']} 天离场 "
        f"{rt['exit']:.2f}（{act:+.2%}）；若只按止损 {stop} 执行，第 {alt_day} 天{how} "
        f"{alt:.2f}（{cf:+.2%}），主观离场{'更优' if act >= cf else '更差'} {abs(act - cf):.2%}"
    )


def plan_section(rts: list[dict[str, Any]], trades: list[dict[str, Any]]) -> list[str]:
    """报告「交易计划与加仓」一节：各回合的初始止损止盈、计划盈亏比与实际 R，以及加仓纪律。

    实际 R = 回合盈亏 ÷ 建仓时的初始风险（建仓数量 × 建仓价到初始止损的距离）。

    Args:
        rts: 完整回合。
        trades: 成交记录。

    Returns:
        Markdown 行；没有可统计的回合与加仓时为空列表。
    """
    body: list[str] = []
    known = [r for r in rts if r.get("entry") is not None]
    if known:
        rrs = [
            trade_plan(1 if r["side"] == "long" else -1, r["entry"], r["init_stop"], r["init_tp"])[
                "rr"
            ]
            for r in known
        ]
        no_stop = sum(r["init_stop"] is None for r in known)
        no_tp = sum(r["init_tp"] is None for r in known)
        low = sum(x is not None and x < RR_REF for x in rrs)
        body.append(
            f"- 建仓 {len(known)} 次：没有初始止损 {no_stop} 次，没有止盈目标 {no_tp} 次，"
            f"计划盈亏比低于 {RR_REF:g}:1 的 {low} 次"
        )
        body.append(
            "\n| 回合（天） | 方向 | 建仓价 | 初始止损 | 初始止盈 | 计划盈亏比 | 离场 | 实际 R | 盈亏 |"
            "\n|---|---|---|---|---|---|---|---|---|"
        )
        for r, rr in zip(known, rrs, strict=True):
            rr_s = f"{rr:.1f}:1" if rr is not None else "-"
            rm = r.get("r_mult")
            rm_s = f"{rm:+.2f}R" if rm is not None else "-"
            body.append(
                f"| {r['open_day']}~{r['close_day']} | {'多' if r['side'] == 'long' else '空'} "
                f"| {r['entry']:.2f} | {r['init_stop'] or '-'} | {r['init_tp'] or '-'} | {rr_s} "
                f"| {r['exit']:.2f} {r['exit_reason']} | {rm_s} | {r['pnl']:,.0f} |"
            )
        body.append("")
    adds = [t for t in trades if t["from_w"] * t["to_w"] > 0 and abs(t["to_w"]) > abs(t["from_w"])]
    if adds:
        cnt = {
            f: sum(f in t.get("flags", []) for t in adds)
            for f in ("亏损加仓", "倒金字塔", "止损未跟进")
        }
        body.append(f"- 加仓 {len(adds)} 次：" + "，".join(f"{k} {v} 次" for k, v in cnt.items()))
        for t in adds:
            if t.get("flags"):
                body.append(
                    f"  - 第 {t['day']} 天 @ {t['price']:.2f} 仓位 {t['from_w']:+.0%}→{t['to_w']:+.0%}："
                    + "、".join(t["flags"])
                )
    return ["\n## 交易计划与加仓", *body] if body else []


def cmd_report(a: argparse.Namespace) -> None:
    """生成结束后的完整报告（揭晓时间段），写入 report.md 并在状态中保存摘要。"""
    p, state, vault = load()
    if not state["finished"]:
        sys.exit("本局尚未结束（防止泄露），先 end")
    h, last = state["hist"], state["cursor"] - 1
    bars = vault["bars"]
    navs = pd.Series([x[1] for x in state["nav"]])
    wts = pd.Series([x[2] for x in state["nav"]])
    closes = pd.Series([x[3] for x in state["nav"]])
    rets = navs.pct_change().dropna()
    total = navs.iloc[-1] / INIT_CASH - 1
    bh = closes.iloc[-1] / closes.iloc[0] - 1
    mdd = (navs / navs.cummax() - 1).min()
    bh_mdd = (closes / closes.cummax() - 1).min()
    sharpe = rets.mean() / rets.std() * math.sqrt(252) if rets.std() > 0 else float("nan")
    rts = state["roundtrips"]
    wins = [r for r in rts if r["pnl"] > 0]
    losses = [r for r in rts if r["pnl"] <= 0]
    trades = state["trades"]
    turnover = sum(abs(t["to_w"] - t["from_w"]) for t in trades)

    calls = []
    for d in state["decisions"]:
        i = d["day"] + h - 1
        if d["view"] in ("long", "short") and i + 1 <= last:
            sgn = 1 if d["view"] == "long" else -1
            r1 = bars[i + 1][3] / bars[i][3] - 1
            r5 = bars[min(i + 5, last)][3] / bars[i][3] - 1
            w_after = d["target"] if d["target"] is not None else d["weight_before"]
            calls.append({
                "conf": d["conf"], "hit1": sgn * r1 > 0, "hit5": sgn * r5 > 0, "w": w_after,
            })  # fmt: skip

    chase = fear = 0
    for t in trades:
        i = t["day"] + h - 1
        prev = bars[i - 1][3] / bars[i - 2][3] - 1
        if t["to_w"] > t["from_w"] and prev > 0.015:
            chase += 1
        if t["to_w"] < t["from_w"] and prev < -0.015 and t["reason"] not in ("止损", "止盈"):
            fear += 1

    real, dates = vault["raw"], vault["dates"]
    fut = pd.Series([b[3] for b in bars[h - 1 :]])
    out: list[str] = []
    P = out.append
    P(f"# 练习报告 {state['id']}  {state['name']}（{state['code']}）\n")
    P("## 揭晓")
    P(f"- 历史窗口：{dates[0]} ~ {dates[h - 1]}（第 0 天 = {dates[h - 1]}）")
    P(f"- 练习期：{dates[h]} ~ {dates[last]}（{len(navs) - 1} 个交易日）")
    P(f"- 真实点位：{real[h - 1][3]:.2f} → {real[last][3]:.2f}（归一化系数 {vault['pscale']:.6f}）")
    P(
        f"- 完整练习窗口行情类型：{REGIME_CN.get(vault['regime'], vault['regime'])}"
        f"（全窗口 {fut.iloc[-1] / fut.iloc[0] - 1:+.2%}）"
    )
    P("- 练习日 ↔ 真实日期：" + "，".join(f"{k}={dates[k + h - 1]}" for k in range(0, last - h + 2, 5)))
    P("")
    P("## 结果")
    P("| 指标 | 你 | 买入持有 |\n|---|---|---|")
    P(f"| 收益 | {total:+.2%} | {bh:+.2%} |")
    P(f"| 最大回撤 | {mdd:.2%} | {bh_mdd:.2%} |")
    P(f"| 超额 | {total - bh:+.2%} | |")
    P(f"| 年化夏普（短期仅供参考） | {sharpe:.2f} | |")
    P(f"| 平均仓位 | {wts.iloc[1:].mean():+.0%} | 100% |")
    P(f"| 成交笔数 / 双边换手 | {len(trades)} / {turnover:.2f} 倍 | |")
    P(f"| 交易成本 | {state['costs']:,.0f} | |\n")
    P("## 过程")
    if rts:
        aw = float(np.mean([r["pnl"] for r in wins])) if wins else 0.0
        al = float(np.mean([r["pnl"] for r in losses])) if losses else 0.0
        hw = np.mean([r["close_day"] - r["open_day"] for r in wins]) if wins else 0
        hl = np.mean([r["close_day"] - r["open_day"] for r in losses]) if losses else 0
        P(
            f"- 完整回合 {len(rts)} 个，胜率 {len(wins) / len(rts):.0%}，平均盈 {aw:,.0f} / 平均亏 {al:,.0f}"
            + (f"，盈亏比 {abs(aw / al):.2f}" if al else "")
        )
        P(f"- 盈利回合平均持有 {hw:.1f} 天，亏损回合平均持有 {hl:.1f} 天")
    if calls:
        P(
            f"- 方向判断 {len(calls)} 次：次日命中 {np.mean([c['hit1'] for c in calls]):.0%}，"
            f"5日命中 {np.mean([c['hit5'] for c in calls]):.0%}"
        )
        P("\n| 置信度 | 次数 | 5日命中 | 平均决策后仓位 |\n|---|---|---|---|")
        for cf in sorted({c["conf"] for c in calls}):
            sub = [c for c in calls if c["conf"] == cf]
            P(
                f"| {cf} | {len(sub)} | {np.mean([c['hit5'] for c in sub]):.0%} "
                f"| {np.mean([c['w'] for c in sub]):+.0%} |"
            )
        P("")
    P(f"- 前一日涨超 1.5% 后加仓 {chase} 次；前一日跌超 1.5% 后主动减仓 {fear} 次")
    P(
        f"- 止损触发 {sum(t['reason'] == '止损' for t in trades)} 次，"
        f"止盈触发 {sum(t['reason'] == '止盈' for t in trades)} 次"
    )
    out.extend(plan_section(rts, trades))
    cfs = [x for x in (_counterfactual(state, vault, r) for r in rts) if x]
    if cfs:
        P("\n## 主观离场 vs 机械止损")
        for x in cfs:
            P(f"- {x}")
    if state["rules"]:
        P("\n## 监控规则")
        for r in state["rules"]:
            if r["triggers"]:
                k = r["triggers"][0] + h - 1
                after = "，".join(
                    f"{n}日后 {bars[k + n][3] / bars[k][3] - 1:+.2%}" for n in (5, 10) if k + n <= last
                )
                P(
                    f"- 「{r['name']}」{r['expr']}（第 {r['created_day']} 天设）：首次触发第 "
                    f"{r['triggers'][0]} 天，收盘 {bars[k][3]:.2f}，{after or '之后数据不足'}；"
                    f"共触发 {len(r['triggers'])} 天"
                )
            else:
                P(f"- 「{r['name']}」{r['expr']}（第 {r['created_day']} 天设）：未触发")
    P("\n## 交易明细")
    P("| 天 | 价格 | 仓位 | 原因 | 加仓提示 |\n|---|---|---|---|---|")
    for t in trades:
        P(
            f"| {t['day']} | {t['price']:.2f} | {t['from_w']:+.0%}→{t['to_w']:+.0%} | {t['reason']} "
            f"| {'、'.join(t.get('flags', []))} |"
        )
    P("\n## 决策记录")
    for d in state["decisions"]:
        if d["target"] is None:
            act = "维持仓位"
        else:
            act = f"目标 {d['target']:+.0%}@{d['fill']}"
            if d.get("limit"):
                act += f" {d['limit']}"
            if d.get("cond") is not None:
                act += f"（条件 {d['cond']}）"
        pl = d.get("plan") or {}
        plan_s = ""
        if pl.get("risk") is not None:
            plan_s += f" 计划风险 {pl['risk']:.2%}"
        if pl.get("rr") is not None:
            plan_s += f" 盈亏比 {pl['rr']:.1f}:1"
        P(
            f"- 第{d['day']}天 收盘{d['close']:.2f} 观点 {d['view']}/{d['conf']}  {act}"
            f"  止损 {d['stop'] or '-'} 止盈 {d['tp'] or '-'}{plan_s}：{d['note']}"
        )
    text = "\n".join(out)
    (p / "report.md").write_text(text, encoding="utf-8")
    state["summary"] = {
        "code": state["code"],
        "name": state["name"],
        "start": dates[h],
        "end": dates[last],
        "regime": vault["regime"],
        "ret": round(float(total), 6),
        "bh": round(float(bh), 6),
        "mdd": round(float(mdd), 6),
        "avg_w": round(float(wts.iloc[1:].mean()), 4),
        "calls": calls,
        "chase": chase,
        "fear": fear,
        "roundtrips": [{"pnl": r["pnl"]} for r in rts],
    }
    save(p, state)
    print(text)
    write_chart(state, vault, final=True)


def cmd_stats(a: argparse.Namespace) -> None:
    """跨局统计：汇总全部已出报告的练习。"""
    rows = []
    for f in sorted(SESS_DIR.glob("*/state.json")):
        s = json.loads(f.read_text(encoding="utf-8"))
        if s.get("summary"):
            rows.append((s["id"], s["summary"]))
    if not rows:
        sys.exit("还没有已出报告的练习")
    print("| 会话 | 指数 | 练习期 | 行情 | 收益 | 买入持有 | 超额 | 回撤 | 平均仓位 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for sid, m in rows:
        print(
            f"| {sid} | {m['name']} | {m['start']}~{m['end']} | {REGIME_CN.get(m['regime'])} "
            f"| {m['ret']:+.2%} | {m['bh']:+.2%} | {m['ret'] - m['bh']:+.2%} | {m['mdd']:.2%} "
            f"| {m['avg_w']:+.0%} |"
        )
    calls = [c for _, m in rows for c in m["calls"]]
    print(f"\n共 {len(rows)} 局，平均收益 {np.mean([m['ret'] for _, m in rows]):+.2%}，"
          f"平均超额 {np.mean([m['ret'] - m['bh'] for _, m in rows]):+.2%}")
    by_reg: dict[str, list[float]] = {}
    for _, m in rows:
        by_reg.setdefault(REGIME_CN.get(m["regime"], m["regime"]), []).append(m["ret"] - m["bh"])
    print("按行情类型平均超额：" + "，".join(f"{k} {np.mean(v):+.2%}（{len(v)}局）" for k, v in by_reg.items()))
    if calls:
        print("\n| 置信度 | 次数 | 5日命中 | 平均决策后仓位 |\n|---|---|---|---|")
        for cf in sorted({c["conf"] for c in calls}):
            sub = [c for c in calls if c["conf"] == cf]
            print(
                f"| {cf} | {len(sub)} | {np.mean([c['hit5'] for c in sub]):.0%} "
                f"| {np.mean([c['w'] for c in sub]):+.0%} |"
            )
    rts = [r for _, m in rows for r in m["roundtrips"]]
    if rts:
        print(f"\n完整回合 {len(rts)} 个，胜率 {np.mean([r['pnl'] > 0 for r in rts]):.0%}")
    print(
        f"追涨加仓 {sum(m['chase'] for _, m in rows)} 次，"
        f"恐慌减仓 {sum(m['fear'] for _, m in rows)} 次"
    )


# ---------------------------------------------------------------- 练习档案
# 助手每局复盘后写入会话目录 review.json，`journal` 汇总全部已结束的会话：
# journal.md 给助手读（结构化、紧凑），journal.html 给用户看（图表与全部复盘内容）。
REVIEW_KEYS = (
    "headline", "phases", "timeline", "good", "improve", "next_focus", "concepts", "notes", "sources",
)  # fmt: skip


def _finished_sessions() -> list[tuple[Path, dict[str, Any]]]:
    """按会话 ID 升序返回全部已出报告的会话目录与状态。"""
    out = []
    for f in sorted(SESS_DIR.glob("*/state.json")):
        s = json.loads(f.read_text(encoding="utf-8"))
        if s.get("finished") and s.get("summary"):
            out.append((f.parent, s))
    return out


def _load_review(p: Path) -> dict[str, Any] | None:
    """读取会话目录下助手写的复盘 review.json；还没写时返回 None。

    Raises:
        SystemExit: 文件不是合法 JSON 或缺少必需字段时退出，并指明文件。
    """
    f = p / "review.json"
    if not f.exists():
        return None
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"{f} 不是合法 JSON：{e}")
    missing = [k for k in REVIEW_KEYS if k not in r]
    if missing:
        sys.exit(f"{f} 缺少字段：{', '.join(missing)}（格式见技能 references/review.md）")
    return r


def _session_record(p: Path, state: dict[str, Any]) -> dict[str, Any]:
    """汇总一局已结束练习的指标、交易、决策、复盘和揭晓后的全窗口图表数据。

    Args:
        p: 会话目录。
        state: 该会话的状态（必须已结束并生成过 report）。

    Returns:
        供 journal.md / journal.html 使用的记录。
    """
    vault = _dec((p / "vault.bin").read_text())
    m = state["summary"]
    h, c = state["hist"], state["cursor"]
    dates = vault["dates"]
    df = features(state, vault)
    calls = m["calls"]

    def dt(day: int) -> str:
        """练习日编号转真实日期。"""
        return str(dates[day + h - 1])

    def ser(col: str) -> list[float | None]:
        """指标列转 JSON 列表（NaN → None）。"""
        return [None if pd.isna(v) else round(float(v), 2) for v in df[col]]

    decisions = []
    for d in state["decisions"]:
        if d["target"] is None:
            act = "维持"
        else:
            act = f"目标 {d['target']:+.0%} @{d['fill']}"
            if d.get("limit"):
                act += f" {d['limit']}"
            if d.get("cond") is not None:
                act += f"（条件 {d['cond']}）"
        decisions.append({
            "day": d["day"], "date": dt(d["day"]), "close": d["close"], "view": d["view"],
            "conf": d["conf"], "action": act, "stop": d["stop"], "note": d["note"],
        })  # fmt: skip
    trades = [
        {"day": t["day"], "date": dt(t["day"]), "price": t["price"], "from_w": t["from_w"],
         "to_w": t["to_w"], "reason": t["reason"]}
        for t in state["trades"]
    ]  # fmt: skip
    marks = [
        {"coord": [dt(t["day"]), t["price"]], "value": "B" if t["to_w"] > t["from_w"] else "S"}
        for t in state["trades"]
    ]
    base = vault["bars"][h - 1][3]
    nav = [None] * (h - 1) + [round(x[1] / INIT_CASH * base, 2) for x in state["nav"]]
    return {
        "id": state["id"],
        "code": state["code"],
        "name": state["name"],
        "start": m["start"],
        "end": m["end"],
        "regime": REGIME_CN.get(m["regime"], m["regime"]),
        "ret": m["ret"],
        "bh": m["bh"],
        "mdd": m["mdd"],
        "avg_w": m["avg_w"],
        "n_trades": len(trades),
        "costs": round(state["costs"], 2),
        "chase": m["chase"],
        "fear": m["fear"],
        "n_calls": len(calls),
        "hit5": float(np.mean([x["hit5"] for x in calls])) if calls else None,
        "conf": {
            str(cf): {
                "n": len(sub),
                "hit5": float(np.mean([x["hit5"] for x in sub])),
                "w": float(np.mean([x["w"] for x in sub])),
            }
            for cf in sorted({x["conf"] for x in calls})
            for sub in [[x for x in calls if x["conf"] == cf]]
        },
        "rules": [
            {"name": r["name"], "expr": r["expr"], "created": r["created_day"],
             "first": r["triggers"][0] if r["triggers"] else None}
            for r in state["rules"]
        ],  # fmt: skip
        "decisions": decisions,
        "trades": trades,
        "review": _load_review(p),
        "chart": {
            "labels": [str(x) for x in dates[:c]],
            "k": [[r.open, r.close, r.low, r.high] for r in df.itertuples()],
            "vol": df["vol"].tolist(),
            "up": (df["close"] >= df["open"]).tolist(),
            "ma20": ser("ma20"),
            "ma60": ser("ma60"),
            "nav": nav,
            "marks": marks,
            "start": h - 1,
        },
    }


def _tag_counts(recs: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """统计复盘条目标签出现的局数，按局数降序。

    Args:
        recs: 会话记录。
        key: "improve" 或 "good"。

    Returns:
        [{"tag", "n", "sessions"}]，同一局内重复的标签只计一次。
    """
    seen: dict[str, list[str]] = {}
    for r in recs:
        if not r["review"]:
            continue
        tags = {t for item in r["review"][key] for t in item.get("tags", [])}
        for t in tags:
            seen.setdefault(t, []).append(r["id"])
    return sorted(
        ({"tag": t, "n": len(v), "sessions": v} for t, v in seen.items()),
        key=lambda x: (-x["n"], x["tag"]),
    )


def _journal_md(recs: list[dict[str, Any]], bad: list[dict[str, Any]], good: list[dict[str, Any]]) -> str:
    """生成给助手读的结构化档案 journal.md。"""
    out: list[str] = []
    P = out.append
    P("# 盘感练习档案（`practice.py journal` 自动生成，勿手改）\n")
    P(f"共 {len(recs)} 局，生成于 {datetime.now():%Y-%m-%d %H:%M}。每局明细在 "
      "`sessions/<会话ID>/`：`report.md` 是引擎报告，`review.json` 是复盘。\n")  # fmt: skip
    P("## 总览")
    P("| 会话 | 指数 | 练习期 | 行情 | 收益 | 买入持有 | 超额 | 回撤 | 平均仓位 | 5日命中 |")
    P("|---|---|---|---|---|---|---|---|---|---|")
    for r in recs:
        hit = f"{r['hit5']:.0%}" if r["hit5"] is not None else "-"
        P(
            f"| {r['id']} | {r['name']} | {r['start']}~{r['end']} | {r['regime']} | {r['ret']:+.2%} "
            f"| {r['bh']:+.2%} | {r['ret'] - r['bh']:+.2%} | {r['mdd']:.2%} | {r['avg_w']:+.0%} | {hit} |"
        )
    P("")
    P("## 跨局统计")
    P(f"- 平均收益 {np.mean([r['ret'] for r in recs]):+.2%}，"
      f"平均超额 {np.mean([r['ret'] - r['bh'] for r in recs]):+.2%}")  # fmt: skip
    by_reg: dict[str, list[float]] = {}
    for r in recs:
        by_reg.setdefault(r["regime"], []).append(r["ret"] - r["bh"])
    P("- 按行情平均超额：" + "，".join(f"{k} {np.mean(v):+.2%}（{len(v)}局）" for k, v in by_reg.items()))
    P(f"- 追涨加仓 {sum(r['chase'] for r in recs)} 次，恐慌减仓 {sum(r['fear'] for r in recs)} 次")
    conf: dict[str, list[tuple[int, float, float]]] = {}
    for r in recs:
        for cf, v in r["conf"].items():
            conf.setdefault(cf, []).append((v["n"], v["hit5"], v["w"]))
    if conf:
        P("\n| 置信度 | 次数 | 5日命中 | 平均决策后仓位 |\n|---|---|---|---|")
        for cf in sorted(conf):
            n = sum(x[0] for x in conf[cf])
            hit = sum(x[0] * x[1] for x in conf[cf]) / n
            w = sum(x[0] * x[2] for x in conf[cf]) / n
            P(f"| {cf} | {n} | {hit:.0%} | {w:+.0%} |")
    P("\n## 反复出现的问题（复盘标签，按局数）")
    P("\n".join(f"- {x['tag']}：{x['n']} 局（{'、'.join(x['sessions'])}）" for x in bad) or "- 暂无")
    P("\n## 反复出现的优点")
    P("\n".join(f"- {x['tag']}：{x['n']} 局" for x in good) or "- 暂无")
    P("\n## 各局要点")
    for r in recs:
        P(f"\n### {r['id']} {r['name']} {r['start']}~{r['end']}（{r['regime']}）")
        rv = r["review"]
        if not rv:
            P("- 尚未写 review.json")
            continue
        P(f"- 总结：{rv['headline']}")
        for it in rv["improve"]:
            P(f"- 改进：{it['title']} [{', '.join(it.get('tags', []))}]")
        for it in rv["good"]:
            P(f"- 优点：{it['title']} [{', '.join(it.get('tags', []))}]")
        for x in rv["next_focus"]:
            P(f"- 下局重点：{x}")
    last = next((r for r in reversed(recs) if r["review"]), None)
    if last:
        P(f"\n## 最近一局（{last['id']}）留下的练习重点")
        P("\n".join(f"{i}. {x}" for i, x in enumerate(last["review"]["next_focus"], 1)))
    return "\n".join(out) + "\n"


def cmd_journal(a: argparse.Namespace) -> None:
    """汇总全部已结束的练习，生成 journal.md（助手读）与 journal.html（用户看）。"""
    recs = [_session_record(p, s) for p, s in _finished_sessions()]
    if not recs:
        sys.exit("还没有已出报告的练习")
    bad, good = _tag_counts(recs, "improve"), _tag_counts(recs, "good")
    md = DATA_ROOT / "journal.md"
    md.write_text(_journal_md(recs, bad, good), encoding="utf-8")
    data = {
        "generated": f"{datetime.now():%Y-%m-%d %H:%M}",
        "sessions": recs,
        "bad": bad,
        "good": good,
    }
    if ECHARTS_LOCAL.exists():
        lib = "<script>" + ECHARTS_LOCAL.read_text(encoding="utf-8") + "</script>"
    else:
        lib = f'<script src="{ECHARTS_CDN}"></script>'
    # 内嵌 JSON 中的 "</" 转义，防止复盘文字提前闭合 <script>
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = JOURNAL_TMPL.replace("__DATA__", payload).replace("<!--ECHARTS-->", lib)
    out = DATA_ROOT / "journal.html"
    out.write_text(html, encoding="utf-8")
    missing = [r["id"] for r in recs if not r["review"]]
    print(f"已汇总 {len(recs)} 局：{md}、{out}")
    if missing:
        print("以下会话还没有 review.json：" + "、".join(missing))


# ---------------------------------------------------------------- 图表
def write_chart(state: dict[str, Any], vault: dict[str, Any], final: bool = False) -> None:
    """生成会话目录下的 chart.html（K 线、均线、布林、同期对比、量、MACD、RSI）。"""
    c = state["cursor"]
    df = features(state, vault)

    def ser(col: str) -> list[float | None]:
        """把指标列转为 JSON 友好的列表（NaN → None）。"""
        return [None if pd.isna(v) else round(float(v), 2) for v in df[col]]

    peers = {}
    for code in dict.fromkeys(state["peers_seen"] + state["watch"]):
        if full_peer(vault, code, c):
            s = pd.Series([r[3] for r in vault["peers"][code][:c]])
            peers[state["names"].get(code, code)] = (s / s.iloc[0] * PRICE_BASE).round(2).tolist()
    navline = [None] * (state["hist"] - 1) + [
        round(x[1] / INIT_CASH * vault["bars"][state["hist"] - 1][3], 2) for x in state["nav"]
    ]
    marks = []
    for t in state["trades"]:
        up = t["to_w"] > t["from_w"]
        marks.append({
            "coord": [str(t["day"]), t["price"]],
            "value": "B" if up else "S",
            "itemStyle": {"color": "#d9433b" if up else "#2f9e5b"},
        })  # fmt: skip
    title = f"{state['name']}（{state['code']}）"
    if final:
        title += f"  {vault['dates'][0]} ~ {vault['dates'][c - 1]}"
    data = {
        "title": title,
        "labels": [str(d) for d in df["day"]],
        "k": [[r.open, r.close, r.low, r.high] for r in df.itertuples()],
        "vol": df["vol"].tolist(),
        "up": (df["close"] >= df["open"]).tolist(),
        "ma": {n: ser(f"ma{n}") for n in (5, 20, 60)},
        "bu": ser("boll_up"),
        "bl": ser("boll_low"),
        "dif": ser("dif"),
        "dea": ser("dea"),
        "rsi": {6: ser("rsi6"), 14: ser("rsi14")},
        "nav": navline,
        "marks": marks,
        "peers": peers,
        "stop": state["stop"],
        "tp": state["tp"],
        "status": status_line(state, vault),
        "start": state["hist"] - 1,
    }
    if ECHARTS_LOCAL.exists():
        lib = "<script>" + ECHARTS_LOCAL.read_text(encoding="utf-8") + "</script>"
    else:
        lib = f'<script src="{ECHARTS_CDN}"></script>'
    html = CHART_TMPL.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    html = html.replace("<!--ECHARTS-->", lib)
    (sess_path() / "chart.html").write_text(html, encoding="utf-8")


CHART_TMPL = r"""<!doctype html><html><head><meta charset="utf-8"><title>盘感练习</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<!--ECHARTS-->
<style>
:root{--bg:#fbfaf7;--fg:#222;--muted:#777;--grid:#e6e3dc}
@media (prefers-color-scheme:dark){:root{--bg:#1b1b1d;--fg:#e8e6e1;--muted:#999;--grid:#333}}
body{margin:0;background:var(--bg);color:var(--fg);font:13px/1.5 system-ui,"Microsoft YaHei",sans-serif}
#st{padding:8px 16px;white-space:pre-wrap;color:var(--muted)}
#c{width:100%;height:calc(100vh - 60px);min-height:820px}
</style></head><body><div id="st"></div><div id="c"></div><script>
const D=__DATA__;document.getElementById('st').textContent=D.status;
const css=getComputedStyle(document.documentElement);
const fg=css.getPropertyValue('--fg'),gr=css.getPropertyValue('--grid'),mu=css.getPropertyValue('--muted');
const hasPeer=Object.keys(D.peers).length>0;
const grids=hasPeer
 ?[{top:30,height:'36%'},{top:'44%',height:'10%'},{top:'57%',height:'9%'},{top:'69%',height:'10%'},{top:'82%',height:'10%'}]
 :[{top:30,height:'46%'},{top:'55%',height:'10%'},{top:'68%',height:'11%'},{top:'82%',height:'11%'}];
grids.forEach(g=>{g.left=60;g.right=60});
const xa=grids.map((g,i)=>({type:'category',data:D.labels,gridIndex:i,
 axisLabel:{show:i===grids.length-1,color:mu},axisLine:{lineStyle:{color:gr}}}));
const ya=grids.map((g,i)=>({scale:true,gridIndex:i,splitLine:{lineStyle:{color:gr}},axisLabel:{color:mu}}));
const L=(name,data,color,extra)=>Object.assign({type:'line',name,data,symbol:'none',color,
 lineStyle:{width:1,color}},extra||{});
const ml=[];
if(D.stop)ml.push({yAxis:D.stop,name:'止损',lineStyle:{color:'#2f9e5b',type:'dashed'}});
if(D.tp)ml.push({yAxis:D.tp,name:'止盈',lineStyle:{color:'#d9433b',type:'dashed'}});
const S=[{type:'candlestick',name:'K',data:D.k,
 itemStyle:{color:'#d9433b',color0:'#2f9e5b',borderColor:'#d9433b',borderColor0:'#2f9e5b'},
 markPoint:{symbol:'pin',symbolSize:28,data:D.marks,label:{fontSize:10}},
 markLine:{symbol:'none',data:ml,label:{formatter:'{b} {c}'}},
 markArea:{silent:true,itemStyle:{color:'rgba(120,120,200,0.07)'},
  data:[[{xAxis:D.labels[D.start]},{xAxis:D.labels[D.labels.length-1]}]]}},
 L('MA5',D.ma[5],'#e3a21a'),L('MA20',D.ma[20],'#3b7dd8'),L('MA60',D.ma[60],'#b04fc4'),
 L('BOLL',D.bu,'#8c8c8c',{lineStyle:{width:1,color:'#8c8c8c',type:'dashed'}}),
 L('BOLL',D.bl,'#8c8c8c',{lineStyle:{width:1,color:'#8c8c8c',type:'dashed'}}),
 L('净值(换算)',D.nav,'#8a6bd1',{lineStyle:{width:1.5,color:'#8a6bd1',type:'dotted'}})];
let gi=1;
if(hasPeer){const pal=['#e3a21a','#3b7dd8','#2f9e5b','#d9433b','#777'];let j=0;
 const base=D.k.map(k=>k[1]);
 S.push(L('主指数',base.map(v=>+(v/base[0]*1000).toFixed(2)),fg,{xAxisIndex:1,yAxisIndex:1,lineStyle:{width:2,color:fg}}));
 for(const [n,v] of Object.entries(D.peers)){const col=pal[j++%5];S.push(L(n,v,col,{xAxisIndex:1,yAxisIndex:1}));}
 gi=2;}
S.push({type:'bar',name:'量',xAxisIndex:gi,yAxisIndex:gi,
 data:D.vol.map((v,i)=>({value:v,itemStyle:{color:D.up[i]?'#d9433b':'#2f9e5b'}}))});
S.push({type:'bar',name:'MACD',xAxisIndex:gi+1,yAxisIndex:gi+1,data:D.dif.map((v,i)=>{
 if(v===null||D.dea[i]===null)return null;const h=+(2*(v-D.dea[i])).toFixed(2);
 return{value:h,itemStyle:{color:h>=0?'#d9433b':'#2f9e5b'}}})});
S.push(L('DIF',D.dif,'#e3a21a',{xAxisIndex:gi+1,yAxisIndex:gi+1}));
S.push(L('DEA',D.dea,'#3b7dd8',{xAxisIndex:gi+1,yAxisIndex:gi+1}));
S.push(L('RSI6',D.rsi[6],'#e3a21a',{xAxisIndex:gi+2,yAxisIndex:gi+2,markLine:{symbol:'none',silent:true,
 data:[{yAxis:70},{yAxis:30}],lineStyle:{color:mu,type:'dashed',width:1},label:{color:mu}}}));
S.push(L('RSI14',D.rsi[14],'#3b7dd8',{xAxisIndex:gi+2,yAxisIndex:gi+2}));
Object.assign(ya[gi+2],{scale:false,min:0,max:100,interval:50});
const ch=echarts.init(document.getElementById('c'));
ch.setOption({backgroundColor:'transparent',animation:false,
 title:{text:D.title,left:16,textStyle:{color:fg,fontSize:14}},
 legend:{top:4,right:16,textStyle:{color:mu},
  data:['MA5','MA20','MA60','BOLL','净值(换算)'].concat(hasPeer?['主指数',...Object.keys(D.peers)]:[])},
 tooltip:{trigger:'axis',axisPointer:{type:'cross'}},axisPointer:{link:[{xAxisIndex:'all'}]},
 grid:grids,xAxis:xa,yAxis:ya,
 dataZoom:[{type:'inside',xAxisIndex:grids.map((g,i)=>i),start:40,end:100}],series:S});
addEventListener('resize',()=>ch.resize());
</script></body></html>"""

JOURNAL_TMPL = r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>盘感练习档案</title><meta name="viewport" content="width=device-width,initial-scale=1">
<!--ECHARTS-->
<style>
:root{--bg:#f7f5f0;--card:#fff;--fg:#1f1f1f;--muted:#6f6c66;--line:#e4e0d8;--accent:#3b5bdb;
 --up:#d9433b;--down:#2f9e5b;--chip:#eef1fb;--warn:#fff4e5;--warnfg:#8a5a00;--ok:#e9f7ef;--okfg:#1f6b3f}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--card:#1f1f22;--fg:#e8e6e1;--muted:#9a978f;
 --line:#34343a;--accent:#8ea2ff;--chip:#262b40;--warn:#33280f;--warnfg:#f0c36d;--ok:#16301f;--okfg:#7fd3a0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.65 system-ui,"Microsoft YaHei","PingFang SC",sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:24px 16px 80px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:20px;margin:0}h3{font-size:15px;margin:22px 0 8px}
.muted{color:var(--muted)}a{color:var(--accent)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;margin-top:20px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin-top:14px}
.tile{border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.tile b{display:block;font-size:18px;font-variant-numeric:tabular-nums}.tile span{font-size:12px;color:var(--muted)}
.pos{color:var(--up)}.neg{color:var(--down)}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;white-space:nowrap}td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.scroll{overflow-x:auto}
.chip{display:inline-block;background:var(--chip);border-radius:999px;padding:1px 9px;margin:2px 4px 2px 0;font-size:12px}
.badge{display:inline-block;border:1px solid var(--line);border-radius:6px;padding:0 8px;font-size:12px;margin-left:8px;vertical-align:middle}
.head{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px}
.headline{margin-top:14px;padding:10px 14px;border-left:3px solid var(--accent);background:var(--chip);border-radius:6px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media (max-width:760px){.cols{grid-template-columns:1fr}}
.box{border-radius:10px;padding:12px 14px}.box.good{background:var(--ok)}.box.bad{background:var(--warn)}
.box h3{margin-top:0}.box.good h3{color:var(--okfg)}.box.bad h3{color:var(--warnfg)}
.box ol{margin:0;padding-left:20px}.box li{margin-bottom:8px}
.chart{width:100%;height:440px;margin-top:14px}
details{margin-top:12px;border:1px solid var(--line);border-radius:8px;padding:8px 12px}
summary{cursor:pointer;font-weight:600}
ul,ol{padding-left:22px}
nav.toc a{display:inline-block;margin:4px 12px 0 0}
</style></head><body><div class="wrap" id="app"></div><script>
const D=__DATA__;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pct=(v,s=true)=>v==null?'-':(s&&v>0?'+':'')+(v*100).toFixed(2)+'%';
const cls=v=>v>0?'pos':v<0?'neg':'';
const chips=t=>(t||[]).map(x=>`<span class="chip">${esc(x)}</span>`).join('');
const avg=a=>a.reduce((x,y)=>x+y,0)/a.length;
const S=D.sessions;
let h=`<h1>盘感练习档案</h1><div class="muted">共 ${S.length} 局 · 生成于 ${esc(D.generated)} · 练习记录，不构成投资建议</div>`;
h+=`<div class="card"><h2>总览</h2><div class="tiles">
<div class="tile"><span>局数</span><b>${S.length}</b></div>
<div class="tile"><span>平均收益</span><b class="${cls(avg(S.map(s=>s.ret)))}">${pct(avg(S.map(s=>s.ret)))}</b></div>
<div class="tile"><span>平均超额</span><b class="${cls(avg(S.map(s=>s.ret-s.bh)))}">${pct(avg(S.map(s=>s.ret-s.bh)))}</b></div>
<div class="tile"><span>平均最大回撤</span><b>${pct(avg(S.map(s=>s.mdd)),false)}</b></div>
<div class="tile"><span>平均仓位</span><b>${Math.round(avg(S.map(s=>s.avg_w))*100)}%</b></div></div>
<h3>各局</h3><div class="scroll"><table><tr><th>会话</th><th>指数</th><th>练习期</th><th>行情</th><th>收益</th><th>买入持有</th><th>超额</th><th>回撤</th><th>平均仓位</th></tr>`;
for(const s of [...S].reverse())h+=`<tr><td><a href="#s${s.id}">${esc(s.id)}</a></td><td>${esc(s.name)}</td><td class="num">${esc(s.start)} ~ ${esc(s.end)}</td><td>${esc(s.regime)}</td>
<td class="num ${cls(s.ret)}">${pct(s.ret)}</td><td class="num ${cls(s.bh)}">${pct(s.bh)}</td><td class="num ${cls(s.ret-s.bh)}">${pct(s.ret-s.bh)}</td><td class="num">${pct(s.mdd,false)}</td><td class="num">${Math.round(s.avg_w*100)}%</td></tr>`;
h+=`</table></div>`;
if(D.bad.length)h+=`<h3>反复出现的问题</h3>`+D.bad.map(x=>`<span class="chip">${esc(x.tag)} × ${x.n}</span>`).join('');
if(D.good.length)h+=`<h3>反复出现的优点</h3>`+D.good.map(x=>`<span class="chip">${esc(x.tag)} × ${x.n}</span>`).join('');
const last=[...S].reverse().find(s=>s.review);
if(last)h+=`<h3>下一局练习重点（来自 ${esc(last.id)}）</h3><ol>${last.review.next_focus.map(x=>`<li>${esc(x)}</li>`).join('')}</ol>`;
h+=`</div>`;
for(const s of [...S].reverse()){
 const r=s.review;
 h+=`<section class="card" id="s${s.id}"><div class="head"><h2>${esc(s.name)}<span class="badge">${esc(s.regime)}</span></h2>
 <span class="muted">${esc(s.start)} ~ ${esc(s.end)} · 会话 ${esc(s.id)}</span></div>
 <div class="tiles"><div class="tile"><span>收益</span><b class="${cls(s.ret)}">${pct(s.ret)}</b></div>
 <div class="tile"><span>买入持有</span><b class="${cls(s.bh)}">${pct(s.bh)}</b></div>
 <div class="tile"><span>超额</span><b class="${cls(s.ret-s.bh)}">${pct(s.ret-s.bh)}</b></div>
 <div class="tile"><span>最大回撤</span><b>${pct(s.mdd,false)}</b></div>
 <div class="tile"><span>平均仓位</span><b>${Math.round(s.avg_w*100)}%</b></div>
 <div class="tile"><span>5日方向命中</span><b>${s.hit5==null?'-':Math.round(s.hit5*100)+'%'}</b></div>
 <div class="tile"><span>成交 / 成本</span><b>${s.n_trades} / ${Math.round(s.costs).toLocaleString()}</b></div></div>`;
 if(r)h+=`<div class="headline">${esc(r.headline)}</div>`;
 h+=`<div class="chart" data-id="${s.id}"></div>`;
 if(!r){h+=`<p class="muted">这一局还没有写复盘。</p>`;}
 else{
  h+=`<div class="cols" style="margin-top:16px"><div class="box good"><h3>做得好的</h3><ol>${r.good.map(x=>`<li><b>${esc(x.title)}</b> ${chips(x.tags)}<div>${esc(x.detail)}</div></li>`).join('')}</ol></div>
  <div class="box bad"><h3>需要改进的</h3><ol>${r.improve.map(x=>`<li><b>${esc(x.title)}</b> ${chips(x.tags)}<div>${esc(x.detail)}</div></li>`).join('')}</ol></div></div>`;
  h+=`<h3>下一局练习重点</h3><ol>${r.next_focus.map(x=>`<li>${esc(x)}</li>`).join('')}</ol>`;
  if(r.phases.length)h+=`<h3>过程</h3><div class="scroll"><table><tr><th>练习日</th><th>阶段</th><th>决策</th><th>结果</th></tr>${r.phases.map(p=>`<tr><td class="num">${esc(p.days)}</td><td>${esc(p.stage)}</td><td>${esc(p.decision)}</td><td>${esc(p.result)}</td></tr>`).join('')}</table></div>`;
  if(r.timeline.length)h+=`<h3>当时的市场背景</h3><div class="scroll"><table><tr><th>练习日</th><th>日期</th><th>事件</th></tr>${r.timeline.map(t=>`<tr><td class="num">${esc(t.day)}</td><td class="num">${esc(t.date)}</td><td>${esc(t.event)}</td></tr>`).join('')}</table></div>`;
  if(r.concepts.length)h+=`<h3>学到的概念</h3><ul>${r.concepts.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`;
  if(r.notes.length)h+=`<h3>备注</h3><ul>${r.notes.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`;
 }
 h+=`<details><summary>决策记录（${s.decisions.length} 条）</summary><div class="scroll"><table><tr><th>天</th><th>日期</th><th>收盘</th><th>观点</th><th>动作</th><th>止损</th><th>理由</th></tr>${s.decisions.map(d=>`<tr><td class="num">${d.day}</td><td class="num">${esc(d.date)}</td><td class="num">${(+d.close).toFixed(2)}</td><td>${esc(d.view)}/${d.conf}</td><td>${esc(d.action)}</td><td class="num">${esc(d.stop??'-')}</td><td>${esc(d.note)}</td></tr>`).join('')}</table></div></details>`;
 h+=`<details><summary>交易明细（${s.trades.length} 笔）</summary><div class="scroll"><table><tr><th>天</th><th>日期</th><th>价格</th><th>仓位</th><th>原因</th></tr>${s.trades.map(t=>`<tr><td class="num">${t.day}</td><td class="num">${esc(t.date)}</td><td class="num">${t.price.toFixed(2)}</td><td class="num">${Math.round(t.from_w*100)}% → ${Math.round(t.to_w*100)}%</td><td>${esc(t.reason)}</td></tr>`).join('')}</table></div></details>`;
 if(s.rules.length)h+=`<details><summary>监控规则（${s.rules.length} 条）</summary><div class="scroll"><table><tr><th>名称</th><th>表达式</th><th>设立</th><th>首次触发</th></tr>${s.rules.map(x=>`<tr><td>${esc(x.name)}</td><td><code>${esc(x.expr)}</code></td><td class="num">第 ${x.created} 天</td><td class="num">${x.first==null?'未触发':'第 '+x.first+' 天'}</td></tr>`).join('')}</table></div></details>`;
 if(r&&r.sources.length)h+=`<details><summary>来源（${r.sources.length}）</summary><ul>${r.sources.map(x=>`<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a></li>`).join('')}</ul></details>`;
 h+=`</section>`;
}
document.getElementById('app').innerHTML=h;
const css=getComputedStyle(document.documentElement),V=n=>css.getPropertyValue(n).trim();
function draw(el){
 const s=S.find(x=>x.id===el.dataset.id),c=s.chart,up=V('--up'),dn=V('--down'),mu=V('--muted'),ln=V('--line');
 const L=(name,data,color,extra)=>Object.assign({type:'line',name,data,symbol:'none',color,lineStyle:{width:1,color}},extra||{});
 const ch=echarts.init(el);
 ch.setOption({backgroundColor:'transparent',animation:false,
  legend:{top:0,right:0,textStyle:{color:mu},data:['MA20','MA60','净值(换算)']},
  tooltip:{trigger:'axis',axisPointer:{type:'cross'}},axisPointer:{link:[{xAxisIndex:'all'}]},
  grid:[{left:56,right:16,top:28,height:'62%'},{left:56,right:16,top:'78%',height:'14%'}],
  xAxis:[0,1].map(i=>({type:'category',data:c.labels,gridIndex:i,axisLabel:{show:i===1,color:mu},axisLine:{lineStyle:{color:ln}}})),
  yAxis:[0,1].map(i=>({scale:true,gridIndex:i,splitLine:{lineStyle:{color:ln}},axisLabel:{color:mu}})),
  dataZoom:[{type:'inside',xAxisIndex:[0,1],startValue:Math.max(0,c.start-60),endValue:c.labels.length-1}],
  series:[{type:'candlestick',name:'K',data:c.k,itemStyle:{color:up,color0:dn,borderColor:up,borderColor0:dn},
   markPoint:{symbol:'pin',symbolSize:30,label:{fontSize:10},data:c.marks.map(m=>Object.assign({},m,{itemStyle:{color:m.value==='B'?up:dn}}))},
   markArea:{silent:true,itemStyle:{color:'rgba(120,120,200,0.08)'},data:[[{xAxis:c.labels[c.start]},{xAxis:c.labels[c.labels.length-1]}]]}},
   L('MA20',c.ma20,'#3b7dd8'),L('MA60',c.ma60,'#b04fc4'),
   L('净值(换算)',c.nav,'#8a6bd1',{lineStyle:{width:1.5,color:'#8a6bd1',type:'dotted'}}),
   {type:'bar',name:'量',xAxisIndex:1,yAxisIndex:1,data:c.vol.map((v,i)=>({value:v,itemStyle:{color:c.up[i]?up:dn}}))}]});
 addEventListener('resize',()=>ch.resize());
}
const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){io.unobserve(e.target);draw(e.target);}}),{rootMargin:'200px'});
document.querySelectorAll('.chart').forEach(el=>io.observe(el));
</script></body></html>"""


# ---------------------------------------------------------------- CLI
def build_parser() -> argparse.ArgumentParser:
    """构造命令行解析器。"""
    ap = argparse.ArgumentParser(description="盲测指数模拟交易练习引擎")
    sp = ap.add_subparsers(dest="cmd", required=True)
    x = sp.add_parser("new", help="开一局新练习")
    x.add_argument("--index", help="指定指数代码；缺省按 --pool 随机")
    x.add_argument("--pool", default="broad", choices=["broad", "all"], help="随机选题池")
    x.add_argument("--hist", type=int, default=160, help="开局展示的历史 K 线数")
    x.add_argument("--days", type=int, default=40, help="练习期最多交易日数")
    x.add_argument("--regime", default="any", choices=["any", *REGIME_CN], help="限定行情类型")
    x.add_argument("--recent-months", type=float, default=12, help="排除最近 N 个月的行情")
    x.add_argument("--watch", default=DEFAULT_WATCH, help="每日自动附带的同期指数")
    x.add_argument("--short", action="store_true", help="允许做空（按股指期货近似）")
    x.add_argument("--seed", type=int, help="随机种子（复现用）")
    x = sp.add_parser("show", help="最近 N 根 K 线（或周线）与状态")
    x.add_argument("--n", type=int, default=10)
    x.add_argument("--weekly", action="store_true", help="看周线（每 5 个交易日合成）")
    sp.add_parser("ind", help="当前技术指标")
    x = sp.add_parser("size", help="按单笔风险与止损距离反推目标仓位（只计算）")
    x.add_argument("--risk", required=True, help="止损触发时愿意亏的净值比例，如 1 或 1%%")
    x.add_argument("--stop", type=float, required=True, help="止损价；高于入场价表示做空")
    x.add_argument("--entry", type=float, help="计划入场价，缺省为当前收盘")
    x = sp.add_parser("levels", help="支撑/阻力合成区间与止损候选（只用已放出的 K 线）")
    x.add_argument("--entry", type=float, help="计划入场价，额外给出按它计算的 ATR 止损")
    x.add_argument("--lookback", type=int, default=60, help="回看 K 线数（找波段与回调）")
    x.add_argument("--zones", type=int, default=4, help="上下各列出的区间数")
    sp.add_parser("list", help="可用指数")
    sp.add_parser("exprvars", help="条件表达式可用变量")
    x = sp.add_parser("peer", help="同期其他指数（同时加入每日关注）")
    x.add_argument("codes")
    x = sp.add_parser("watch", help="设置每日关注的同期指数")
    x.add_argument("codes")
    x = sp.add_parser("order", help="记录决策与订单")
    x.add_argument("--target", type=float, help="目标仓位；省略表示维持")
    x.add_argument("--fill", default="open", choices=["open", "close", "limit"])
    x.add_argument("--limit", type=float, help="限价")
    x.add_argument("--valid", type=int, default=1, help="限价单有效天数")
    x.add_argument("--if-close-above", type=float, help="尾盘单条件：收盘高于")
    x.add_argument("--if-close-below", type=float, help="尾盘单条件：收盘低于")
    x.add_argument("--stop", help="止损价；none 取消")
    x.add_argument("--tp", help="止盈价；none 取消")
    x.add_argument("--view", required=True, choices=["long", "short", "neutral"])
    x.add_argument("--conf", type=int, required=True, choices=[1, 2, 3, 4, 5])
    x.add_argument("--note", default="")
    x = sp.add_parser("rule", help="监控规则（如转多条件）")
    x.add_argument("action", choices=["add", "list", "off"])
    x.add_argument("--name")
    x.add_argument("--expr")
    x = sp.add_parser("next", help="推进 N 天或直到条件成立")
    x.add_argument("--n", type=int, help="推进天数；与 --until 同用时为上限")
    x.add_argument("--until", help="条件表达式，如 'close<ma20'")
    sp.add_parser("end", help="以当前收盘价平仓结束")
    sp.add_parser("report", help="结束后的完整报告")
    sp.add_parser("stats", help="跨局统计")
    sp.add_parser("journal", help="汇总全部已结束练习：journal.md（助手读）与 journal.html（用户看）")
    return ap


def main() -> None:
    """命令行入口。"""
    a = build_parser().parse_args()
    globals()[f"cmd_{a.cmd}"](a)


if __name__ == "__main__":
    main()
