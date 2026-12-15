"""Offline educational paper-trading engine with visibly fictional moving demo prices."""
import math
import sqlite3
from datetime import datetime, timezone

DEMO_MARKETS = {
    "DEMO01": {"id": "DEMO01", "question": "هل سيرتفع مؤشر افتراضي؟", "yes": 0.62, "no": 0.38},
    "DEMO02": {"id": "DEMO02", "question": "هل سيتجاوز أصل افتراضي مستوى محدداً؟", "yes": 0.44, "no": 0.56},
    "DEMO03": {"id": "DEMO03", "question": "هل سيتحقق حدث تجريبي؟", "yes": 0.53, "no": 0.47},
}

MARKET_ALIASES = {
    "DEMO1": "DEMO01", "DEMO001": "DEMO01",
    "DEMO2": "DEMO02", "DEMO002": "DEMO02",
    "DEMO3": "DEMO03", "DEMO003": "DEMO03",
}


def normalize_market_id(market_id):
    market_id = str(market_id).strip().upper()
    return MARKET_ALIASES.get(market_id, market_id)


class PaperEngine:
    def __init__(self, path="paper_trading.db"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS accounts(
          chat_id INTEGER PRIMARY KEY, balance REAL NOT NULL DEFAULT 1000,
          risk_pct REAL NOT NULL DEFAULT 2, paused INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS positions(
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          market_id TEXT NOT NULL, outcome TEXT NOT NULL, entry_price REAL NOT NULL,
          shares REAL NOT NULL, stake REAL NOT NULL, status TEXT NOT NULL DEFAULT 'OPEN',
          pnl REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        """)
        self.db.commit()

    def _account(self, chat_id):
        self.db.execute("INSERT OR IGNORE INTO accounts(chat_id) VALUES(?)", (chat_id,))
        self.db.commit()
        return self.db.execute("SELECT * FROM accounts WHERE chat_id=?", (chat_id,)).fetchone()

    def _simulated_yes_price(self, market_id, now=None):
        """Return a deterministic time-varying fictional quote, never an exchange price."""
        market_id = normalize_market_id(market_id)
        if market_id not in DEMO_MARKETS:
            raise KeyError("معرّف السوق غير موجود. استخدم /markets")
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        minutes = now.timestamp() / 60.0
        market_index = int(market_id[-1]) - 1
        phase = market_index * 1.31
        base = DEMO_MARKETS[market_id]["yes"]
        movement = (
            0.025 * math.sin((2.0 * math.pi * minutes / 90.0) + phase)
            + 0.012 * math.sin((2.0 * math.pi * minutes / 27.0) + phase * 1.7)
        )
        return round(max(0.05, min(0.95, base + movement)), 6)

    def _price(self, market_id, outcome, now=None):
        market_id = normalize_market_id(market_id)
        if market_id not in DEMO_MARKETS:
            raise KeyError("معرّف السوق غير موجود. استخدم /markets")
        if outcome not in ("YES", "NO"):
            raise ValueError("النتيجة يجب أن تكون YES أو NO")
        yes_price = self._simulated_yes_price(market_id, now)
        return yes_price if outcome == "YES" else round(1.0 - yes_price, 6)

    def buy(self, chat_id, market_id, outcome, amount, now=None):
        market_id = normalize_market_id(market_id)
        a = self._account(chat_id)
        if a["paused"]:
            raise ValueError("المحاكاة متوقفة. استخدم /resume")
        if amount <= 0:
            raise ValueError("المبلغ يجب أن يكون أكبر من صفر")
        if amount > a["balance"]:
            raise ValueError("الرصيد الافتراضي غير كافٍ")
        if amount > a["balance"] * a["risk_pct"] / 100:
            raise ValueError(f"المبلغ يتجاوز حد المخاطرة {a['risk_pct']:.1f}% من الرصيد.")
        price = self._price(market_id, outcome, now)
        shares = amount / price
        self.db.execute("UPDATE accounts SET balance=balance-? WHERE chat_id=?", (amount, chat_id))
        cur = self.db.execute(
            "INSERT INTO positions(chat_id,market_id,outcome,entry_price,shares,stake,created_at) VALUES(?,?,?,?,?,?,?)",
            (chat_id, market_id, outcome, price, shares, amount, (now or datetime.now(timezone.utc)).isoformat())
        )
        self.db.commit()
        return (f"🧪 صفقة افتراضية #{cur.lastrowid}\n{market_id} — {outcome}\n"
                f"سعر الدخول: {price:.3f}\nالحصة: {shares:.2f}\nالمبلغ: {amount:.2f} وحدة افتراضية")

    def portfolio(self, chat_id, now=None):
        a = self._account(chat_id)
        open_rows = self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN'", (chat_id,)
        ).fetchall()
        value = sum(r["shares"] * self._price(r["market_id"], r["outcome"], now) for r in open_rows)
        unrealized = value - sum(r["stake"] for r in open_rows)
        return (f"💼 المحفظة الافتراضية\nالرصيد النقدي: {a['balance']:.2f}\n"
                f"قيمة المراكز: {value:.2f}\nالربح/الخسارة غير المحققة: {unrealized:+.2f}\n"
                f"الإجمالي: {a['balance']+value:.2f}\n"
                f"حد الصفقة: {a['risk_pct']:.1f}%\nالحالة: {'متوقفة' if a['paused'] else 'نشطة'}")

    def trades(self, chat_id, now=None):
        rows = self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN' ORDER BY id DESC LIMIT 20",
            (chat_id,)
        ).fetchall()
        if not rows:
            return "لا توجد صفقات افتراضية مفتوحة."
        lines = []
        for r in rows:
            mark = self._price(r["market_id"], r["outcome"], now)
            value = r["shares"] * mark
            pnl = value - r["stake"]
            lines.append(
                f"#{r['id']} {r['market_id']} {r['outcome']} | دخول {r['entry_price']:.3f} | "
                f"السعر الحالي {mark:.3f} | الحصة {r['shares']:.2f} | "
                f"القيمة {value:.2f} | ربح/خسارة غير محققة {pnl:+.2f}"
            )
        return "\n\n".join(lines)

    def sell(self, chat_id, position_id, now=None):
        r = self.db.execute(
            "SELECT * FROM positions WHERE id=? AND chat_id=? AND status='OPEN'",
            (position_id, chat_id)
        ).fetchone()
        if not r:
            raise KeyError("الصفقة غير موجودة أو مغلقة")
        price = self._price(r["market_id"], r["outcome"], now)
        proceeds = r["shares"] * price
        pnl = proceeds - r["stake"]
        self.db.execute("UPDATE accounts SET balance=balance+? WHERE chat_id=?", (proceeds, chat_id))
        self.db.execute("UPDATE positions SET status='CLOSED',pnl=? WHERE id=?", (pnl, position_id))
        self.db.commit()
        return (f"تم إغلاق الصفقة الافتراضية #{position_id}\nسعر الإغلاق: {price:.3f}\n"
                f"العائد: {proceeds:.2f}\nالربح/الخسارة: {pnl:+.2f} وحدة افتراضية")

    def performance(self, chat_id, now=None):
        a = self._account(chat_id)
        closed = self.db.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl FROM positions "
            "WHERE chat_id=? AND status='CLOSED'", (chat_id,)
        ).fetchone()
        open_rows = self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN'", (chat_id,)
        ).fetchall()
        unrealized = sum(
            r["shares"] * self._price(r["market_id"], r["outcome"], now) - r["stake"]
            for r in open_rows
        )
        return (f"📈 الأداء التجريبي\nالرصيد النقدي: {a['balance']:.2f}\n"
                f"الصفقات المغلقة: {closed['n']}\n"
                f"الربح/الخسارة المحققة: {closed['pnl']:+.2f}\n"
                f"الصفقات المفتوحة: {len(open_rows)}\n"
                f"الربح/الخسارة غير المحققة: {unrealized:+.2f}\n"
                f"إجمالي الربح/الخسارة: {closed['pnl'] + unrealized:+.2f}")

    def set_risk(self, chat_id, pct):
        if not 0.1 <= pct <= 10:
            raise ValueError("اختر نسبة بين 0.1% و10%.")
        self._account(chat_id)
        self.db.execute("UPDATE accounts SET risk_pct=? WHERE chat_id=?", (pct, chat_id))
        self.db.commit()
        return f"تم ضبط الحد الأقصى للصفقة الافتراضية على {pct:.1f}%."

    def set_paused(self, chat_id, paused):
        self._account(chat_id)
        self.db.execute("UPDATE accounts SET paused=? WHERE chat_id=?", (int(paused), chat_id))
        self.db.commit()

    def reset(self, chat_id):
        self.db.execute("DELETE FROM positions WHERE chat_id=?", (chat_id,))
        self.db.execute(
            "INSERT INTO accounts(chat_id,balance,risk_pct,paused) VALUES(?,1000,2,0) "
            "ON CONFLICT(chat_id) DO UPDATE SET balance=1000,risk_pct=2,paused=0",
            (chat_id,)
        )
        self.db.commit()
