Review 2026-12-05 16:32 UTC
اختراق (breakout): عدد الصفقات المغلقة: 13. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (99% من الساعات). ساعات كان ناقصها شرط واحد بس: 656، وإشارات كاملة: 12.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو turning_green (61% من الساعات). ساعات كان ناقصها شرط واحد بس: 911، وإشارات كاملة: 440.
المقارنة: اختراق (breakout) رصيد 9852.46$ و شراء النزول (dip) رصيد 9158.30$، ولو اشتريت العملات واحتفظت بيها: 8475.53$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 56% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت technical 52%، crypto_majors 55%، macro 52%، altcoins 51%، والسوق نفسه كان طالع 47% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 3 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10112.672, "base_equity": 9731.823, "test_trades": 36, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "LOOKBACK", "current": 12, "proposed": 48, "test_equity": 10107.577, "base_equity": 9731.823, "test_trades": 17, "both_halves_better": true, "reliable": false, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 25, "test_equity": 9004.966, "base_equity": 8361.331, "test_trades": 50, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "TP", "current": 0.03, "proposed": 0.02, "test_equity": 8687.771, "base_equity": 8361.331, "test_trades": 71, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}