# 執行: pip install streamlit yfinance plotly pandas
#       streamlit run stock_dashboard.py
# 注意: 右側指標是「替代公式」,不是原軟體的公式
import pandas as pd
import requests
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf
from plotly.subplots import make_subplots

PANELS = {"啟動": 20, "蓄勢": 60, "波段": 120, "布局": 240, "自在": 480}
YELLOW, BLUE, PINK = "#f2b92c", "#6fb6f0", "#e58ab0"

st.set_page_config(page_title="自選看板", layout="wide")

MARKETS = {"台股(輸入代號)": None, "台指期(僅日週月)": "TXF", "加權指數": "^TWII",
           "黃金期貨": "GC=F", "那斯達克100期貨": "NQ=F", "美元/台幣": "TWD=X",
           "美元/日圓": "JPY=X", "日圓/台幣": "JPYTWD=X", "歐元/美元": "EURUSD=X",
           "美元/人民幣": "CNY=X", "自訂 Yahoo 代號": ""}
# 週期: (下載間隔, 下載範圍)
FRAMES = {"日K": ("1d", "max"), "週K": ("1d", "max"), "月K": ("1d", "max"),
          "1分": ("1m", "7d"), "5分": ("5m", "60d"), "15分": ("15m", "60d"),
          "30分": ("30m", "60d"), "60分": ("60m", "730d"), "240分": ("60m", "730d")}
AGG = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}

@st.cache_data(ttl=3600, show_spinner="下載台指期中")
def load_txf():
    """FinMind 日盤資料,每天取成交量最大的月份合約(未做換月調整)。"""
    start = (pd.Timestamp.today() - pd.DateOffset(years=10)).strftime("%Y-%m-%d")
    res = requests.get("https://api.finmindtrade.com/api/v4/data", timeout=60,
                       params={"dataset": "TaiwanFuturesDaily", "data_id": "TX",
                               "start_date": start})
    res.raise_for_status()
    d = pd.DataFrame(res.json()["data"])
    d = d[(d.trading_session == "position") & ~d.contract_date.astype(str).str.contains("/")]
    d = d[d.close > 0].sort_values("volume").groupby("date").tail(1).sort_values("date")
    d = d.rename(columns={"open": "Open", "max": "High", "min": "Low",
                          "close": "Close", "volume": "Volume"})
    d.index = pd.to_datetime(d.date)
    return d[list(AGG)]

@st.cache_data(ttl=30, show_spinner="下載資料中")
def load_yahoo(symbol, interval, period):
    df = yf.Ticker(symbol).history(period=period, interval=interval)
    if df.empty:
        return df
    if interval == "1d":
        df.index = df.index.tz_localize(None)
    else:
        df.index = df.index.tz_convert("Asia/Taipei").tz_localize(None)
    return df[list(AGG)].dropna(subset=["Close"])

def load(symbol, is_tw, frame):
    interval, period = FRAMES[frame]
    if symbol == "TXF":
        if interval != "1d":
            return pd.DataFrame()
        df = load_txf()
    else:
        for s in ([symbol + ".TW", symbol + ".TWO"] if is_tw else [symbol]):
            df = load_yahoo(s, interval, period)
            if not df.empty:
                break
    if df.empty:
        return df
    if frame in ("週K", "月K"):
        g = df.index.to_period("W" if frame == "週K" else "M")
        last = df.index.to_series().groupby(g).last()
        df = df.groupby(g).agg(AGG)
        df.index = pd.DatetimeIndex(last)
    elif frame == "240分":
        df = df.resample("4h", origin="start_day", offset="9h").agg(AGG).dropna(subset=["Close"])
    return df

def lines(close, n):
    """黃=收盤價對 n 根均線的乖離率; 藍、粉=黃線的兩條均線。想換公式改這裡。"""
    dyn = (close / close.rolling(n).mean() - 1) * 100
    return pd.DataFrame({"動態": dyn,
                         "動能": dyn.rolling(n).mean(),
                         "趨勢": dyn.rolling(int(n * 1.5)).mean()})

# 滑鼠移到任一邊,兩邊同時畫出同一時間的直線
LINK_JS = """
var g = document.getElementById('{plot_id}');
g.on('plotly_hover', function(e) {
  var x = e.points[0].x;
  var line = function(ref) { return {type:'line', xref:ref, yref:'paper', x0:x, x1:x,
      y0:0, y1:1, line:{color:'#f2b92c', width:1}}; };
  Plotly.relayout(g, {shapes:[line('x'), line('x3')]});
});
"""

name = st.sidebar.selectbox("商品", list(MARKETS))
is_tw = MARKETS[name] is None
if is_tw:
    symbol = st.sidebar.text_input("股票代號", "3017").strip()
elif MARKETS[name] == "":
    symbol = st.sidebar.text_input("Yahoo 代號", "AAPL").strip()
else:
    symbol = MARKETS[name]
frame = st.radio("週期", list(FRAMES), horizontal=True)
count = st.sidebar.slider("顯示 K 棒數", 60, 1200, 300)
auto = st.sidebar.checkbox("每 60 秒自動更新", True)

@st.fragment(run_every=60 if auto else None)
def board():
    try:
        df = load(symbol, is_tw, frame)
    except Exception as err:
        st.error(f"下載失敗,請稍後再試:{err}")
        return
    if len(df) < 2:
        st.error("沒有資料。台指期只提供日、週、月K;其他商品請確認代號。")
        return
    c = df["Close"]
    ind = {k: lines(c, n) for k, n in PANELS.items()}
    above = pd.DataFrame({k: (v["動態"] > v["動能"]) & (v["動態"] > v["趨勢"])
                          for k, v in ind.items()})
    all5 = above.all(axis=1)
    signal = all5 & ~all5.shift(fill_value=False)
    st.write(f"**{name} {symbol}** 最新 {c.iloc[-1]:,.4g}({c.index[-1]:%Y-%m-%d %H:%M}),"
             f"目前 {int(above.iloc[-1].sum())}/5 組黃線在粉線與藍線之上")
    short = [k for k in PANELS if ind[k]["趨勢"].isna().iloc[-1]]
    if short:
        st.warning("此週期的資料量不足,部分線畫不出來:" + "、".join(short))

    view = df.tail(count)
    fmt = "%Y-%m-%d" if FRAMES[frame][0] == "1d" else "%m-%d %H:%M"
    x = list(view.index.strftime(fmt))
    specs = [[{"rowspan": 4}, {}], [None, {}], [None, {}], [None, {}], [{}, {}]]
    fig = make_subplots(rows=5, cols=2, specs=specs, column_widths=[.58, .42],
                        vertical_spacing=.035, horizontal_spacing=.05,
                        subplot_titles=["K線", "啟動", "蓄勢", "波段", "布局", "量", "自在"])
    fig.add_trace(go.Candlestick(x=x, open=view.Open, high=view.High, low=view.Low,
                  close=view.Close, name="K", increasing_line_color="#e5484d",
                  decreasing_line_color="#30a46c"), 1, 1)
    for n, color in ((9, YELLOW), (22, BLUE), (220, PINK)):
        fig.add_scatter(x=x, y=c.rolling(n).mean().tail(len(view)), name=f"{n}MA",
                        line=dict(color=color, width=1.2), row=1, col=1)
    fig.add_scatter(x=x, y=(view.Low * .995).where(signal.tail(len(view))), mode="markers",
                    name="五組站上", marker=dict(symbol="triangle-up", size=10, color="white"),
                    row=1, col=1)
    fig.add_bar(x=x, y=view.Volume, name="量", marker_color="#8a8f98", row=5, col=1)
    for row, key in enumerate(PANELS, 1):
        for col_name, color in (("動態", YELLOW), ("動能", BLUE), ("趨勢", PINK)):
            fig.add_scatter(x=x, y=ind[key][col_name].tail(len(view)), name=key + col_name,
                            line=dict(color=color, width=1.2), row=row, col=2)
    fig.update_layout(height=820, template="plotly_dark", showlegend=False,
                      margin=dict(l=10, r=10, t=30, b=10), hovermode="x",
                      xaxis_rangeslider_visible=False)
    fig.update_xaxes(type="category", nticks=6, matches="x", showticklabels=False)
    fig.update_xaxes(showticklabels=True, row=5)
    st.iframe(fig.to_html(include_plotlyjs="cdn", post_script=LINK_JS,
                          config={"responsive": True}), height=850)

board()
