Review 2026-12-05 00:13 UTC
اختراق (breakout): عدد الصفقات المغلقة: 11. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (99% من الساعات). ساعات كان ناقصها شرط واحد بس: 460، وإشارات كاملة: 7.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو rsi_oversold (67% من الساعات). ساعات كان ناقصها شرط واحد بس: 550، وإشارات كاملة: 176.
المقارنة: اختراق (breakout) رصيد 9811.05$ و شراء النزول (dip) رصيد 9248.04$، ولو اشتريت العملات واحتفظت بيها: 8786.89$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 40% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت macro 52%، technical 52%، crypto_majors 55%، altcoins 51%، والسوق نفسه كان طالع 48% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 3 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "LOOKBACK", "current": 12, "proposed": 48, "test_equity": 10082.231, "base_equity": 9773.006, "test_trades": 15, "both_halves_better": true, "reliable": false, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10059.388, "base_equity": 9773.006, "test_trades": 34, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 25, "test_equity": 9195.301, "base_equity": 8503.157, "test_trades": 29, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 30, "test_equity": 8859.623, "base_equity": 8503.157, "test_trades": 40, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}