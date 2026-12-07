"""اتصال Bybit V5 (التداول الفوري فقط) ومصادر المعنويات والأخبار."""
import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from decimal import Decimal, ROUND_DOWN


def http(url, data=None, headers=None):
    h = {"User-Agent": "cryptobot/1.0", **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=15) as r:
        return r.read()


# رموز تعني أن الأمر رُفض قطعاً ولم يُنشأ. أي رمز آخر يعامل على أن حالته غير معروفة.
DEFINITE = {10001, 10003, 10004, 10005, 170124, 170130, 170131, 170134, 170136, 170137,
            170140, 170193, 170194}
NOT_FOUND = 170213


class BybitError(RuntimeError):
    def __init__(self, message, code):
        super().__init__(f"Bybit: {message} ({code})")
        self.code = code


class Bybit:
    def __init__(self, cfg):
        self.base = cfg["testnet_url"] if cfg["mode"] == "testnet" else cfg["live_url"]
        self.key, self.secret = cfg["api_key"], cfg["api_secret"]
        self.direction = cfg.get("stop_trigger_direction", 2)

    def call(self, path, params, signed=False, post=False):
        query = urllib.parse.urlencode(params)
        body = json.dumps(params, separators=(",", ":")) if post else None
        headers = {"Content-Type": "application/json"}
        if signed:
            ts, window = str(int(time.time() * 1000)), "5000"
            payload = ts + self.key + window + (body if post else query)
            headers.update({
                "X-BAPI-API-KEY": self.key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": window,
                "X-BAPI-SIGN": hmac.new(self.secret.encode(), payload.encode(), hashlib.sha256).hexdigest(),
            })
        url = self.base + path + ("" if post else "?" + query)
        out = json.loads(http(url, body.encode() if post else None, headers))
        if out.get("retCode") != 0:
            raise BybitError(out.get("retMsg"), out.get("retCode"))
        return out["result"]

    def candles(self, symbol, interval, limit=1000):
        """الشموع المغلقة، الأقدم أولاً. يجلب على دفعات إن زاد الطلب عن 1000."""
        rows, end = [], None
        while len(rows) < limit:
            params = {"category": "spot", "symbol": symbol, "interval": interval, "limit": 1000}
            if end:
                params["end"] = end
            batch = self.call("/v5/market/kline", params)["list"]     # الأحدث أولاً
            if not batch:
                break
            rows += batch
            end = int(batch[-1][0]) - 1
            if len(batch) < 1000:
                break
        rows = list(reversed(rows[:limit]))[:-1]                      # دون الشمعة غير المغلقة
        keys = ("time", "open", "high", "low", "close", "volume")
        return {k: [int(x[i]) if i == 0 else float(x[i]) for x in rows] for i, k in enumerate(keys)}

    def price(self, symbol):
        r = self.call("/v5/market/tickers", {"category": "spot", "symbol": symbol})
        return float(r["list"][0]["lastPrice"])

    def rules(self, symbol):
        """حدود الأوامر الفعلية من المنصة."""
        info = self.call("/v5/market/instruments-info", {"category": "spot", "symbol": symbol})["list"][0]
        lot = info["lotSizeFilter"]
        return {"min_amt": float(lot["minOrderAmt"]), "min_qty": float(lot.get("minOrderQty") or 0),
                "step": lot["basePrecision"], "tick": info["priceFilter"]["tickSize"],
                "base": info["baseCoin"]}

    def sellable(self, symbol, wanted):
        """الكمية المتاحة للبيع مقربة لأسفل حسب دقة المنصة."""
        r = self.rules(symbol)
        w = self.call("/v5/account/wallet-balance",
                      {"accountType": "UNIFIED", "coin": r["base"]}, signed=True)
        coins = w["list"][0]["coin"]
        have = float(coins[0]["walletBalance"]) if coins else 0.0
        return round_down(min(wanted, have), r["step"])

    def send_market(self, symbol, side, qty, link_id):
        self.call("/v5/order/create", {
            "category": "spot", "symbol": symbol, "side": side, "orderType": "Market", "qty": qty,
            "marketUnit": "quoteCoin" if side == "Buy" else "baseCoin", "orderLinkId": link_id,
        }, signed=True, post=True)

    def send_stop(self, symbol, qty, trigger, link_id):
        """وقف خسارة محفوظ على المنصة (أمر TP/SL فوري يحجز الكمية)."""
        params = {"category": "spot", "symbol": symbol, "side": "Sell", "orderType": "Market",
                  "qty": qty, "marketUnit": "baseCoin", "triggerPrice": trigger,
                  "orderFilter": "tpslOrder", "orderLinkId": link_id}
        if self.direction:        # 2 = يتفعل عند الهبوط. الوثائق تذكره للعقود، فيجرب على testnet
            params["triggerDirection"] = self.direction
        self.call("/v5/order/create", params, signed=True, post=True)

    def cancel(self, symbol, link_id, kind="Order"):
        """kind: Order لأمر السوق، tpslOrder لأمر الوقف."""
        self.call("/v5/order/cancel", {"category": "spot", "symbol": symbol, "orderLinkId": link_id,
                                       "orderFilter": kind}, signed=True, post=True)

    def order(self, symbol, link_id, kind=None):
        """آخر حالة معروفة للأمر، أو None إن لم يظهر على المنصة."""
        for only in ([kind, None] if kind else [None]):     # أوامر الوقف قد تحتاج orderFilter
            for path in ("/v5/order/realtime", "/v5/order/history"):
                params = {"category": "spot", "symbol": symbol, "orderLinkId": link_id}
                if only:
                    params["orderFilter"] = only
                r = self.call(path, params, signed=True)
                if r["list"]:
                    return r["list"][0]
        return None


FINAL = ("Filled", "PartiallyFilledCanceled", "Cancelled", "Rejected", "Deactivated")


def round_down(value, step):
    step = Decimal(step)
    return format((Decimal(str(value)) / step).to_integral_value(ROUND_DOWN) * step, "f")


def market_extra(client, symbol):
    """معلومات إضافية. أي مصدر يتعذر يتم تجاهله ويمتنع وكيله عن التصويت."""
    extra = {}
    try:
        extra["fear_greed"] = int(json.loads(http("https://api.alternative.me/fng/"))["data"][0]["value"])
    except Exception:
        pass
    try:
        if hasattr(client, "funding"):            # مصدر آخر غير Bybit يعرف معدل التمويل بنفسه
            extra["funding"] = float(client.funding(symbol))
        else:
            r = client.call("/v5/market/tickers", {"category": "linear", "symbol": symbol})
            extra["funding"] = float(r["list"][0]["fundingRate"])
    except Exception:
        pass
    try:
        root = ET.fromstring(http("https://cointelegraph.com/rss"))
        extra["headlines"] = [i.findtext("title", "") for i in root.iter("item")][:30]
    except Exception:
        pass
    return extra

