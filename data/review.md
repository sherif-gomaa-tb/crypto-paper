Review 2026-12-05 05:44 UTC
اختراق (breakout): عدد الصفقات المغلقة: 11. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (99% من الساعات). ساعات كان ناقصها شرط واحد بس: 547، وإشارات كاملة: 8.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو turning_green (61% من الساعات). ساعات كان ناقصها شرط واحد بس: 648، وإشارات كاملة: 290.
المقارنة: اختراق (breakout) رصيد 9811.05$ و شراء النزول (dip) رصيد 9429.68$، ولو اشتريت العملات واحتفظت بيها: 8816.17$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 47% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت macro 52%، technical 52%، crypto_majors 55%، altcoins 51%، والسوق نفسه كان طالع 48% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 3 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "LOOKBACK", "current": 12, "proposed": 48, "test_equity": 10082.231, "base_equity": 9773.006, "test_trades": 15, "both_halves_better": true, "reliable": false, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10059.388, "base_equity": 9773.006, "test_trades": 34, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 25, "test_equity": 9105.043, "base_equity": 8635.238, "test_trades": 38, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "DROP", "current": 0.04, "proposed": 0.08, "test_equity": 8958.627, "base_equity": 8635.238, "test_trades": 56, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}