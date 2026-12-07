"""python validate.py             اختبار على أسعار Bybit الحقيقية، وهو وحده ما يفتح قفل الحقيقي
python validate.py --synthetic  فحص سلوك على أسعار مصطنعة، دون إنترنت"""
import sys

import engine
import validation
from app import HERE, allocate, load_config, save
from bybit import Bybit


def show(name, r):
    print(f"\n{name}: {'نجح' if r['passed'] else 'لم ينجح'}")
    for kind, m in r["regimes"].items():
        if m["months"]:
            print(f"  سوق {kind} ({m['months']} شهر): البرنامج {m['return_pct']:+.2f}% | السوق "
                  f"{m['buy_hold_pct']:+.1f}% | صفقات/شهر {m['trades']:.1f} | رسوم/شهر {m['fees_pct']:.2f}%")
        else:
            print(f"  سوق {kind}: لا توجد بيانات")
    for label, t in (("فترة الاختبار المنفصلة", r["test"]), ("نفسها دون تعلم", r["test_without_learning"])):
        print(f"  {label}: {t['return_pct']:+.2f}% | تراجع {t['max_drawdown_pct']:.1f}% | "
              f"صفقات {t['trades']} | رسوم/شهر {t['fees_pct_month']:.2f}%")
    for reason in r["reasons"]:
        print("  -", reason)


def compare(c, cfg, rules):
    """يقارن بمقياس التعلم السابق (0.01 بحد 1). للعرض فقط ولا يغير الإعدادات."""
    other = validation.evaluate(c, {**cfg, "learn_scale": 0.01, "learn_clip": 1.0}, rules)["test"]
    print(f"  للمقارنة، المقياس السابق 0.01 بحد 1: {other['return_pct']:+.2f}% | "
          f"تراجع {other['max_drawdown_pct']:.1f}% | صفقات {other['trades']}")


def main():
    cfg = load_config(checking=True)
    if "--synthetic" in sys.argv:
        plan = [("صاعد", 3), ("جانبي", 3), ("هابط", 3), ("صاعد", 2), ("جانبي", 2), ("هابط", 2)]
        for seed in (1, 2, 3):
            c = validation.synthetic(plan, seed)
            show(f"مصطنع {seed}", validation.evaluate(c, cfg, engine.RULES))
            compare(c, cfg, engine.RULES)
        return print("\nبيانات مصطنعة: لم يتغير قفل التداول الحقيقي.")
    if cfg["interval"] != "60":
        raise SystemExit("الاختبار مصمم لشموع الساعة (interval = 60)")
    client = Bybit({**cfg, "mode": "paper"})
    shares, _ = allocate({**cfg, "mode": "paper"}, client, HERE)
    report = {"fingerprint": validation.fingerprint(cfg), "symbols": {}}
    for symbol, share in shares.items():
        candles = client.candles(symbol, cfg["interval"], cfg["validation_candles"])
        # يختبر بالميزانية المخصصة للعملة وحدود المنصة الفعلية
        result = validation.evaluate(candles, {**cfg, "budget_usdt": share}, client.rules(symbol))
        report["symbols"][symbol] = result
        show(symbol, result)
        compare(candles, {**cfg, "budget_usdt": share}, client.rules(symbol))
    save(HERE / validation.FILE, report)
    print("\nنتائج الماضي لا تضمن المستقبل. لا تعدل الإعدادات مراراً حتى تنجح، فهذا هو over-fit بعينه.")


if __name__ == "__main__":
    main()

