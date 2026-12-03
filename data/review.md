Review 2026-12-03 15:57 UTC
اختراق (breakout): عدد الصفقات المغلقة: 0. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (93% من الساعات). ساعات كان ناقصها شرط واحد بس: 41، وإشارات كاملة: 4.
شراء النزول (dip): عدد الصفقات المغلقة: 0. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو down_6pct_from_24h_high (20% من الساعات). ساعات كان ناقصها شرط واحد بس: 12، وإشارات كاملة: 36.
المقارنة: اختراق (breakout) رصيد 10000.00$ و شراء النزول (dip) رصيد 10000.00$، ولو اشتريت العملات واحتفظت بيها: 10277.19$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 69% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت macro 52%، technical 52%، crypto_majors 55%، altcoins 51%، والسوق نفسه كان طالع 48% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 1 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "LOOKBACK", "current": 12, "proposed": 48, "test_equity": 10260.72, "base_equity": 10028.853, "test_trades": 10, "both_halves_better": false, "reliable": false, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10200.934, "base_equity": 10028.853, "test_trades": 25, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "DROP", "current": 0.04, "proposed": 0.08, "test_equity": 9572.255, "base_equity": 9200.015, "test_trades": 26, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 30, "test_equity": 9499.371, "base_equity": 9200.015, "test_trades": 24, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}