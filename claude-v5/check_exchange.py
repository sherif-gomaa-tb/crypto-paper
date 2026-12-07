"""تجربة الأوامر على Bybit بأقل حجم: شراء، وضع وقف، إلغاؤه، ثم بيع.
اضبط mode على testnet أولاً، ثم live. أوقف app.py قبل التشغيل."""
import time

import engine
import validation
from app import CHECK_FILE, HERE, Bot, allocate, live_gates, load_config, read_json, save
from bybit import Bybit


def wait(label, done, action, seconds=30):
    for _ in range(seconds):
        if done():
            return print("  تم:", label)
        action()
        time.sleep(1)
    raise SystemExit(f"فشل: {label}. راجع حسابك على Bybit: قد يوجد رصيد أو أمر مفتوح")


def explain_rejected_stop(cfg, symbol, client, bot):
    """إن رُفض الوقف مع triggerDirection يجرب دونه ليحدد السبب، ثم يبيع كمية التجربة.
    لا يعتبر الفحص ناجحاً: يجب تعديل الإعداد وإعادته."""
    s, reason, found = bot.state, bot.state["warn"], False
    if cfg["stop_trigger_direction"] and not s["stop"]:
        client.direction, s["stop_retry_at"] = 0, 0
        bot.protect()
        found = bool(s["stop"] and s["stop"]["seen"])
    wait("بيع كمية التجربة", lambda: s["qty"] == 0 and not s["pending"],
         lambda: bot.reconcile() if s["pending"] else bot.trade("sell", client.price(symbol), "تجربة"))
    hint = 'نجح دون triggerDirection: ضع "stop_trigger_direction": 0 ثم أعد الفحص' if found else ""
    raise SystemExit(f"فشل وضع الوقف: {reason}. {hint}")


def run(cfg, symbol, client, folder):
    rules, price = client.rules(symbol), client.price(symbol)
    floor = max(rules["min_amt"], rules["min_qty"] * price) / (1 - cfg["stop_loss_pct"] / 100) * 1.1
    test = {**cfg, "symbol": symbol, "budget_usdt": round(floor * 2, 2),
            "trade_fraction": 0.01, "max_trade_fraction": 0.6}
    folder.mkdir(exist_ok=True)
    old = read_json(folder / f"state_{cfg['mode']}_{symbol}.json", {})
    if old:
        test["budget_usdt"] = old["budget"]
    bot = Bot(test, client, folder)
    s = bot.state
    if s["pending"] or s["qty"]:
        raise SystemExit(f"تجربة سابقة لم تكتمل. راجع Bybit ثم احذف المجلد {folder.name}")
    print(f"{symbol}: شراء بحوالي {floor:.2f} USDT")
    bot.trade("buy", price, "تجربة")
    wait("تنفيذ الشراء", lambda: s["qty"] > 0 and not s["pending"], bot.reconcile)
    bot.protect()
    if not s["stop"]:
        explain_rejected_stop(cfg, symbol, client, bot)

    def stop_live():
        o = client.order(symbol, s["stop"]["id"], "tpslOrder")
        return bool(o) and o["orderStatus"] == "Untriggered"

    wait("ظهور أمر الوقف على المنصة", stop_live, lambda: None)
    print(f"  قبلت المنصة أمر الوقف مع stop_trigger_direction={cfg['stop_trigger_direction']}")
    wait("إلغاء الوقف والبيع", lambda: s["qty"] == 0 and not s["pending"],
         lambda: bot.reconcile() if s["pending"] else bot.trade("sell", client.price(symbol), "تجربة"))
    print(f"  نتيجة التجربة (رسوم وفرق سعر): {s['cash'] - s['budget']:.4f} USDT")


def main():
    cfg = load_config(checking=True)
    if cfg["mode"] == "paper":
        raise SystemExit('غير mode إلى "testnet" أو "live" أولاً')
    word = "I_ACCEPT_RISK" if cfg["mode"] == "live" else "YES"
    kind = "أموال حقيقية" if cfg["mode"] == "live" else "رصيد تجريبي"
    if input(f"سيتم إرسال أوامر بـ{kind}. اكتب {word} للمتابعة: ").strip() != word:
        raise SystemExit("ألغيت التجربة")
    client = Bybit(cfg)
    symbols = list(allocate(cfg, client, HERE)[0])
    if cfg["mode"] == "live":
        live_gates(cfg, HERE, symbols, checking=True)   # لا أوامر حقيقية قبل نجاح الاختبارات
    for symbol in symbols:
        run(cfg, symbol, client, HERE / "check_state")
        if cfg["mode"] == "live":
            ok = read_json(HERE / CHECK_FILE, {})
            ok[symbol] = {"time": time.strftime("%Y-%m-%d %H:%M"),
                          "fingerprint": validation.fingerprint(cfg)}
            save(HERE / CHECK_FILE, ok)
    print("نجحت التجربة. لاحظ أن تنفيذ الوقف عند هبوط السعر لا تختبره هذه التجربة.")


if __name__ == "__main__":
    main()

