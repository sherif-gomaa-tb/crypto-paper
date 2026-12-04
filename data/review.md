Review 2026-12-04 07:44 UTC
اختراق (breakout): عدد الصفقات المغلقة: 8. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (99% من الساعات). ساعات كان ناقصها شرط واحد بس: 172، وإشارات كاملة: 7.
شراء النزول (dip): عدد الصفقات المغلقة: 14. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو rsi_oversold (75% من الساعات). ساعات كان ناقصها شرط واحد بس: 200، وإشارات كاملة: 93.
المقارنة: اختراق (breakout) رصيد 9848.40$ و شراء النزول (dip) رصيد 10094.61$، ولو اشتريت العملات واحتفظت بيها: 10082.20$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 42% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت macro 52%، technical 52%، crypto_majors 55%، altcoins 51%، والسوق نفسه كان طالع 48% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 2 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "LOOKBACK", "current": 12, "proposed": 48, "test_equity": 10125.034, "base_equity": 9852.169, "test_trades": 13, "both_halves_better": true, "reliable": false, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10084.423, "base_equity": 9852.169, "test_trades": 32, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "DROP", "current": 0.04, "proposed": 0.08, "test_equity": 9519.267, "base_equity": 9125.739, "test_trades": 29, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 30, "test_equity": 9444.383, "base_equity": 9125.739, "test_trades": 25, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}