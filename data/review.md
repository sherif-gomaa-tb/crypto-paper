Review 2026-12-04 18:45 UTC
اختراق (breakout): عدد الصفقات المغلقة: 9. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه.
اختراق (breakout): أكتر شرط بيمنع الدخول هو price_above_24h_high (99% من الساعات). ساعات كان ناقصها شرط واحد بس: 269، وإشارات كاملة: 7.
شراء النزول (dip): أكتر شرط بيمنع الدخول هو rsi_oversold (75% من الساعات). ساعات كان ناقصها شرط واحد بس: 380، وإشارات كاملة: 129.
المقارنة: اختراق (breakout) رصيد 9846.73$ و شراء النزول (dip) رصيد 9707.65$، ولو اشتريت العملات واحتفظت بيها: 9712.73$. الفترة قصيرة، فالفرق ممكن يكون صدفة.
حالة السوق في الفترة المسجلة: 34% من الساعات كانت العملة نازلة 5% أو أكتر خلال 24 ساعة.
المستشارين (قواعد ثابتة): في تجربة على آخر 238 يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت macro 52%، technical 52%، crypto_majors 55%، altcoins 51%، والسوق نفسه كان طالع 48% من الأيام. الفرق صغير ومش دليل على مهارة.
سجل المستشارين: 2 يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع.
{"strategy": "breakout", "param": "LOOKBACK", "current": 12, "proposed": 48, "test_equity": 10082.231, "base_equity": 9808.545, "test_trades": 15, "both_halves_better": true, "reliable": false, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "breakout", "param": "VOL_MULT", "current": 1.2, "proposed": 2.0, "test_equity": 10059.388, "base_equity": 9808.545, "test_trades": 34, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "volume"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 25, "test_equity": 9324.18, "base_equity": 8779.999, "test_trades": 25, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}
{"strategy": "dip", "param": "RSI_MAX", "current": 35, "proposed": 30, "test_equity": 9275.951, "base_equity": 8779.999, "test_trades": 29, "both_halves_better": true, "reliable": true, "status": "PROPOSED_NEEDS_OWNER_APPROVAL", "notes": ["backtest-pitfalls", "small-samples", "rsi"]}