"""Paper-trading engine using live Binance Spot prices; balances and orders remain virtual."""
import math
import sqlite3
from datetime import datetime, timezone

from crypto_scanner import get_spot_price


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
        CREATE TABLE IF NOT EXISTS reserved_wallets(
          chat_id INTEGER PRIMARY KEY, balance REAL NOT NULL DEFAULT 0
        );
        """)
        self.db.commit()

    def _account(self, chat_id):
        self.db.execute("INSERT OR IGNORE INTO accounts(chat_id) VALUES(?)", (chat_id,))
        self.db.commit()
        return self.db.execute("SELECT * FROM accounts WHERE chat_id=?", (chat_id,)).fetchone()

    def _price(self, market_id, outcome="BUY", now=None):
        if outcome != "BUY":
            raise ValueError("نوع الصفقة المدعوم هو BUY فقط في تداول Spot.")
        return get_spot_price(str(market_id).strip().upper())

    def buy(self, chat_id, market_id, outcome, amount, now=None):
        symbol = str(market_id).strip().upper()
        outcome = str(outcome).strip().upper()
        account = self._account(chat_id)
        if account["paused"]:
            raise ValueError("المحاكاة متوقفة. استخدم /resume")
        if outcome != "BUY":
            raise ValueError("استخدم BUY فقط، مثال: /paperbuy BTCUSDT BUY 20")
        if amount <= 0:
            raise ValueError("المبلغ يجب أن يكون أكبر من صفر")
        if amount > account["balance"]:
            raise ValueError("الرصيد الافتراضي غير كافٍ")
        if amount > account["balance"] * account["risk_pct"] / 100:
            raise ValueError(f"المبلغ يتجاوز حد المخاطرة {account['risk_pct']:.1f}% من الرصيد.")
        price = self._price(symbol)
        quantity = amount / price
        timestamp = (now or datetime.now(timezone.utc)).isoformat()
        cur = self.db.execute(
            "INSERT INTO positions(chat_id,market_id,outcome,entry_price,shares,stake,created_at) VALUES(?,?,?,?,?,?,?)",
            (chat_id, symbol, "BUY", price, quantity, amount, timestamp)
        )
        self.db.execute("UPDATE accounts SET balance=balance-? WHERE chat_id=?", (amount, chat_id))
        self.db.commit()
        return (f"🧪 شراء افتراضي #{cur.lastrowid} — {symbol}\n"
                f"سعر Binance عند الدخول: {price:.10g} USDT\n"
                f"الكمية: {quantity:.10g} {symbol[:-4]}\n"
                f"القيمة: {amount:.2f} USDT افتراضية")

    def _open_positions(self, chat_id):
        return self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN'", (chat_id,)
        ).fetchall()

    def portfolio_balance(self, chat_id):
        return float(self._account(chat_id)["balance"])

    def reserved_wallet_balance(self, chat_id):
        self.db.execute("INSERT OR IGNORE INTO reserved_wallets(chat_id) VALUES(?)", (chat_id,))
        self.db.commit()
        row = self.db.execute(
            "SELECT balance FROM reserved_wallets WHERE chat_id=?", (chat_id,)
        ).fetchone()
        return float(row["balance"])

    def withdraw_to_reserved_wallet(self, chat_id, amount):
        """Transfer available paper cash to a separate ledger without pausing trading."""
        amount = float(amount)
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("مبلغ التحويل يجب أن يكون أكبر من صفر.")
        amount = round(amount, 8)
        self._account(chat_id)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            account = self.db.execute(
                "SELECT balance FROM accounts WHERE chat_id=?", (chat_id,)
            ).fetchone()
            available = float(account["balance"])
            if amount > available + 1e-8:
                raise ValueError("المبلغ أكبر من الرصيد النقدي المتاح؛ أموال الصفقات المفتوحة محجوزة.")
            self.db.execute("INSERT OR IGNORE INTO reserved_wallets(chat_id) VALUES(?)", (chat_id,))
            self.db.execute("UPDATE accounts SET balance=balance-? WHERE chat_id=?", (amount, chat_id))
            self.db.execute("UPDATE reserved_wallets SET balance=balance+? WHERE chat_id=?", (amount, chat_id))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {
            "trading_balance": round(available - amount, 8),
            "wallet_balance": self.reserved_wallet_balance(chat_id),
            "withdrawn": amount,
        }

    def portfolio(self, chat_id, now=None):
        account = self._account(chat_id)
        wallet_balance = self.reserved_wallet_balance(chat_id)
        rows = self._open_positions(chat_id)
        value = sum(row["shares"] * self._price(row["market_id"]) for row in rows)
        unrealized = value - sum(row["stake"] for row in rows)
        return (f"💼 المحفظة الافتراضية — أسعار Binance Spot\nرصيد التداول المتاح: {account['balance']:.2f} USDT\n"
                f"المحفظة الاحتياطية: {wallet_balance:.2f} USDT\n"
                f"قيمة المراكز: {value:.2f} USDT\nالربح/الخسارة غير المحققة: {unrealized:+.2f} USDT\n"
                f"الإجمالي: {account['balance']+value:.2f} USDT\n"
                f"حد الصفقة: {account['risk_pct']:.1f}%\nالحالة: {'متوقفة' if account['paused'] else 'نشطة'}")

    def trades(self, chat_id, now=None):
        rows = self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN' ORDER BY id DESC LIMIT 20",
            (chat_id,)
        ).fetchall()
        if not rows:
            return "لا توجد صفقات افتراضية مفتوحة."
        lines = []
        for row in rows:
            mark = self._price(row["market_id"])
            value = row["shares"] * mark
            pnl = value - row["stake"]
            lines.append(
                f"#{row['id']} {row['market_id']} BUY | دخول {row['entry_price']:.10g} | "
                f"السعر الحالي {mark:.10g} USDT | الكمية {row['shares']:.10g} | "
                f"القيمة {value:.2f} USDT | ربح/خسارة غير محققة {pnl:+.2f} USDT"
            )
        return "\n\n".join(lines)

    def sell(self, chat_id, position_id, now=None):
        row = self.db.execute(
            "SELECT * FROM positions WHERE id=? AND chat_id=? AND status='OPEN'",
            (position_id, chat_id)
        ).fetchone()
        if not row:
            raise KeyError("الصفقة غير موجودة أو مغلقة")
        price = self._price(row["market_id"])
        proceeds = row["shares"] * price
        pnl = proceeds - row["stake"]
        self.db.execute("UPDATE accounts SET balance=balance+? WHERE chat_id=?", (proceeds, chat_id))
        self.db.execute("UPDATE positions SET status='CLOSED',pnl=? WHERE id=?", (pnl, position_id))
        self.db.commit()
        return (f"تم إغلاق الصفقة الافتراضية #{position_id}\nسعر Binance عند الإغلاق: {price:.10g} USDT\n"
                f"العائد: {proceeds:.2f} USDT\nالربح/الخسارة: {pnl:+.2f} USDT افتراضية")

    def performance(self, chat_id, now=None):
        account = self._account(chat_id)
        closed = self.db.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl FROM positions "
            "WHERE chat_id=? AND status='CLOSED'", (chat_id,)
        ).fetchone()
        rows = self._open_positions(chat_id)
        unrealized = sum(row["shares"] * self._price(row["market_id"]) - row["stake"] for row in rows)
        return (f"📈 الأداء التجريبي — أسعار Binance Spot\nالرصيد النقدي: {account['balance']:.2f} USDT\n"
                f"الصفقات المغلقة: {closed['n']}\n"
                f"الربح/الخسارة المحققة: {closed['pnl']:+.2f} USDT\n"
                f"الصفقات المفتوحة: {len(rows)}\n"
                f"الربح/الخسارة غير المحققة: {unrealized:+.2f} USDT\n"
                f"إجمالي الربح/الخسارة: {closed['pnl'] + unrealized:+.2f} USDT")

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
