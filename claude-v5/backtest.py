"""اختبار الاستراتيجية على أسعار حقيقية سابقة: python backtest.py"""
import engine
from app import load_config
from bybit import Bybit

cfg = load_config()
client = Bybit({**cfg, "mode": "paper"})
share = cfg["budget_usdt"] / len(cfg["symbols"])
for symbol in cfg["symbols"]:
    candles = client.candles(symbol, cfg["interval"], cfg["tune_candles"])
    r = engine.backtest(candles, {**cfg, "budget_usdt": share}, 0.25)
    print(symbol)
    print(f"  عائد البرنامج:        {r['return_pct']:.2f}%")
    print(f"  الشراء والاحتفاظ:     {r['buy_hold_pct']:.2f}%  (للمقارنة، بكامل المبلغ)")
    print(f"  أقصى تراجع:           {r['max_drawdown_pct']:.2f}%")
    print(f"  عدد الصفقات المغلقة:  {r['trades']}")
print("نتائج الماضي لا تضمن المستقبل.")

