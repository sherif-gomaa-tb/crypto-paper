Review 2026-12-05 21:32 UTC
اختراق (breakout): عدد الصفقات المغلقة: 16. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (99% من الساعات). ساعات كان ناقصها شرط واحد بس: 678، وإشارات كاملة: 14.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو turning_green (58% من الساعات). ساعات كان ناقصها شرط واحد بس: 1030، وإشارات كاملة: 530.
المقارنة: اختراق (breakout) رصيد 9886.60$ و شراء النزول (dip) رصيد 9158.30$، ولو اشتريت العملات واحتفظت بيها: 8785.17$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 60% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت technical 52%، crypto_majors 55%، macro 52%، altcoins 51%، والسوق نفسه كان طالع 47% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 3 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10372.06, "base_equity": 10052.46, "test_trades": 59, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 1.5, "test_equity": 10201.968, "base_equity": 10052.46, "test_trades": 66, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 25, "test_equity": 9928.802, "base_equity": 9354.297, "test_trades": 40, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 30, "test_equity": 9795.928, "base_equity": 9354.297, "test_trades": 48, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}