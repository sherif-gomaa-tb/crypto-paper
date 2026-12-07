"""بيانات Binance العامة (السعر والشموع وحدود الأوامر) بديلاً عن Bybit.

لا مفاتيح ولا تداول: هذا الملف يقرأ بيانات السوق العامة فقط، ويعمل في وضع paper.
"""
import json
import os
import urllib.parse
import urllib.request

# data-api.binance.vision هو نفس بيانات السوق العامة لـ Binance لكنه غير محجوب عن الولايات المتحدة.
HOSTS = ("https://data-api.binance.vision", "https://api.binance.com")

INTERVAL = {"1": "1m", "3": "3m", "5": "5m", "15": "15m", "30": "30m", "60": "1h",
            "120": "2h", "240": "4h", "360": "6h", "720": "12h", "D": "1d", "W": "1w", "M": "1M"}


def get(url, params=None):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "cryptobot/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


# كاش محلي يقلل عدد الطلبات عند تشغيل عشرات العملات: نفس البيانات، طلبات أقل بكثير.
_PRICES = {"at": 0.0, "map": {}}
_INFO = {"at": 0.0, "map": {}}
PRICE_TTL, INFO_TTL = 10.0, 3600.0


def _bulk(path, cache, ttl):
    import time
    now = time.time()
    if cache["map"] and now - cache["at"] < ttl:
        return cache["map"]
    data = get(HOSTS[0] + path)
    cache["map"], cache["at"] = data, now
    return data


class Binance:
    """نفس واجهة Bybit التي يستخدمها البوت في وضع paper: price وcandles وrules."""

    def __init__(self, cfg):
        if cfg.get("mode") != "paper":
            raise SystemExit("بيانات Binance هنا للقراءة فقط. شغّل paper فقط أو استخدم Bybit للتداول الحقيقي")
        chosen = (cfg.get("feed_url") or os.environ.get("FEED_URL") or "").rstrip("/")
        self.hosts = [chosen] if chosen else []
        self.hosts += [h for h in HOSTS if h != chosen]
        self.direction = cfg.get("stop_trigger_direction", 2)

    def call(self, path, params=None):
        last = None
        for host in self.hosts:
            try:
                return get(host + path, params)
            except Exception as e:      # نجرّب المضيف التالي قبل أن نستسلم
                last = e
        raise RuntimeError(f"Binance: تعذر الوصول للبيانات ({last})")

    def candles(self, symbol, interval, limit=1000):
        """الشموع المغلقة، الأقدم أولاً، بنفس شكل شموع Bybit."""
        step = INTERVAL.get(str(interval))
        if not step:
            raise RuntimeError(f"Binance: فاصل زمني غير معروف ({interval})")
        rows, end = [], None
        while len(rows) < limit:
            params = {"symbol": symbol, "interval": step, "limit": 1000}
            if end:
                params["endTime"] = end
            batch = self.call("/api/v3/klines", params)      # الأقدم أولاً
            if not batch:
                break
            rows = batch + rows
            end = int(batch[0][0]) - 1                        # ما قبل أول شمعة وصلت
            if len(batch) < 1000:
                break
        rows = sorted(rows, key=lambda x: int(x[0]))[-limit:]
        rows = rows[:-1]                                      # دون الشمعة غير المغلقة
        keys = ("time", "open", "high", "low", "close", "volume")
        return {k: [int(x[i]) if i == 0 else float(x[i]) for x in rows] for i, k in enumerate(keys)}

    def low_minutes(self, symbol, minutes=1):
        """أدنى سعر في الدقائق الأخيرة، بما فيها الشمعة الجارية: يفحص الوقف بين اللقطات."""
        rows = self.call("/api/v3/klines", {"symbol": symbol, "interval": "1m",
                                            "limit": max(2, int(minutes) + 1)})
        if not rows:
            return None
        rows = sorted(rows, key=lambda x: int(x[0]))[-max(1, int(minutes)):]
        return min(float(r[3]) for r in rows)

    def price(self, symbol):
        try:
            for row in _bulk("/api/v3/ticker/price", _PRICES, PRICE_TTL):
                if row["symbol"] == symbol:
                    return float(row["price"])
        except Exception:
            pass
        return float(self.call("/api/v3/ticker/price", {"symbol": symbol})["price"])

    def prices(self):
        """كل الأسعار في طلب واحد (كاش ١٠ ثوانٍ): للعرض فقط، بلا طلب لكل عملة."""
        return {row["symbol"]: float(row["price"])
                for row in _bulk("/api/v3/ticker/price", _PRICES, PRICE_TTL)}

    def rules(self, symbol):
        """حدود الأوامر الفعلية من المنصة."""
        try:
            table = _INFO["map"].get("symbols") or {}
            if not table:
                rows = _bulk("/api/v3/exchangeInfo", _INFO, INFO_TTL)
                table = {r["symbol"]: r for r in rows["symbols"]}
                _INFO["map"] = {"symbols": table}
            if symbol in table:
                return self._rules_of(table[symbol])
        except Exception:
            pass
        info = self.call("/api/v3/exchangeInfo", {"symbol": symbol})["symbols"][0]
        return self._rules_of(info)

    @staticmethod
    def _rules_of(info):
        """نفس حساب الحدود من بيانات المنصة، مشتركاً بين الطلب المفرد والكاش."""
        filters = {f["filterType"]: f for f in info["filters"]}
        lot = filters.get("LOT_SIZE", {})
        notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL") or {}
        floor = notional.get("minNotional") or notional.get("notional") or 5.0
        return {"min_amt": float(floor), "min_qty": float(lot.get("minQty") or 0),
                "step": lot.get("stepSize") or "0.000001",
                "tick": filters.get("PRICE_FILTER", {}).get("tickSize") or "0.01",
                "base": info["baseAsset"]}

    def funding(self, symbol):
        """معدل التمويل من عقود Binance. يتعذر من بعض المناطق فيمتنع الوكيل عن التصويت."""
        return float(get("https://fapi.binance.com/fapi/v1/premiumIndex",
                         {"symbol": symbol})["lastFundingRate"])


def feed_name(client):
    return "Binance" if isinstance(client, Binance) else "Bybit"

