"""Paper-trading engine using live Binance Spot prices; balances and orders remain virtual."""
import math
import os
import sqlite3
import tempfile
from pathlib import Path
from threading import RLock
from functools import wraps
from datetime import datetime, timezone

from crypto_scanner import get_spot_price


def _db_serialized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._db_lock:
            return method(self, *args, **kwargs)
    return wrapper


class PaperEngine:
    def __init__(self, path="paper_trading.db"):
        self._db_lock = RLock()
        self.db_path = str(path)
        if self.db_path != ":memory:" and not self.db_path.startswith("file:"):
            Path(self.db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            self.db_path, check_same_thread=False, timeout=30,
            isolation_level="DEFERRED", uri=self.db_path.startswith("file:")
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=30000")
        self.db.execute("PRAGMA synchronous=FULL")
        if self.db_path != ":memory:" and "mode=memory" not in self.db_path:
            self.db.execute("PRAGMA journal_mode=WAL")
        integrity = self.db.execute("PRAGMA quick_check").fetchone()[0]
        if integrity != "ok":
            self.db.close()
            raise sqlite3.DatabaseError(f"Paper trading database integrity check failed: {integrity}")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS accounts(
          chat_id INTEGER PRIMARY KEY, balance REAL NOT NULL DEFAULT 10,
          risk_pct REAL NOT NULL DEFAULT 1, auto_trade_amount REAL NOT NULL DEFAULT 5, paused INTEGER NOT NULL DEFAULT 0, auto_enabled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS positions(
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          market_id TEXT NOT NULL, outcome TEXT NOT NULL, entry_price REAL NOT NULL,
          shares REAL NOT NULL, stake REAL NOT NULL, status TEXT NOT NULL DEFAULT 'OPEN',
          pnl REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL, closed_at TEXT, stop_loss REAL, take_profit REAL, is_auto INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS reserved_wallets(
          chat_id INTEGER PRIMARY KEY, balance REAL NOT NULL DEFAULT 0
        );
        """)
        self.db.execute("""
        CREATE TABLE IF NOT EXISTS app_migrations(
          version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """)
        migration = "paper_starting_balance_10_usdt"
        if not self.db.execute("SELECT 1 FROM app_migrations WHERE version=?", (migration,)).fetchone():
            self.db.execute("""
                UPDATE accounts SET balance=10
                WHERE balance=1000
                  AND NOT EXISTS (
                    SELECT 1 FROM positions
                    WHERE positions.chat_id=accounts.chat_id AND positions.status='OPEN'
                  )
            """)
            self.db.execute("INSERT INTO app_migrations(version) VALUES(?)", (migration,))
            self.db.commit()
        # Backward-compatible migration for databases created before close timestamps.
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(positions)")}
        if "closed_at" not in columns:
            self.db.execute("ALTER TABLE positions ADD COLUMN closed_at TEXT")
        for name, definition in (("stop_loss", "REAL"), ("take_profit", "REAL"), ("is_auto", "INTEGER NOT NULL DEFAULT 0")):
            if name not in columns:
                self.db.execute(f"ALTER TABLE positions ADD COLUMN {name} {definition}")
        account_columns = {row["name"] for row in self.db.execute("PRAGMA table_info(accounts)")}
        if "auto_enabled" not in account_columns:
            self.db.execute("ALTER TABLE accounts ADD COLUMN auto_enabled INTEGER NOT NULL DEFAULT 0")
        if "auto_trade_amount" not in account_columns:
            self.db.execute("ALTER TABLE accounts ADD COLUMN auto_trade_amount REAL NOT NULL DEFAULT 20")
        account_columns = {row["name"] for row in self.db.execute("PRAGMA table_info(accounts)")}
        if "compound_balance" not in account_columns:
            self.db.execute("ALTER TABLE accounts ADD COLUMN compound_balance REAL NOT NULL DEFAULT 0")
        self.db.execute("""
        CREATE TABLE IF NOT EXISTS profit_withdrawals(
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          amount REAL NOT NULL, created_at TEXT NOT NULL
        )
        """)
        self.db.execute("""
        CREATE TABLE IF NOT EXISTS profit_allocations(
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          amount REAL NOT NULL, created_at TEXT NOT NULL
        )
        """)
        self.db.commit()

    @_db_serialized
    def backup_database(self, destination):
        """Create and verify a consistent SQLite snapshot without stopping trading."""
        target = Path(destination).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
        os.close(fd)
        try:
            with sqlite3.connect(temporary, timeout=30) as backup_db:
                self.db.backup(backup_db, pages=256, sleep=0.05)
                check = backup_db.execute("PRAGMA integrity_check").fetchone()[0]
                if check != "ok":
                    raise sqlite3.DatabaseError(f"Backup integrity check failed: {check}")
                required = {"accounts", "positions", "reserved_wallets", "profit_withdrawals", "profit_allocations"}
                found = {row[0] for row in backup_db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )}
                if not required.issubset(found):
                    raise sqlite3.DatabaseError("Backup is missing required paper-ledger tables.")
                backup_db.commit()
            os.replace(temporary, target)
            return {"path": str(target), "bytes": target.stat().st_size, "integrity": "ok"}
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    @_db_serialized
    def database_health(self):
        """Return non-sensitive SQLite health metadata, never account or trade contents."""
        integrity = self.db.execute("PRAGMA quick_check").fetchone()[0]
        return {
            "integrity": integrity,
            "journal_mode": self.db.execute("PRAGMA journal_mode").fetchone()[0],
            "foreign_keys": bool(self.db.execute("PRAGMA foreign_keys").fetchone()[0]),
            "database_path_configured": bool(self.db_path),
        }

    @_db_serialized
    def _account(self, chat_id):
        self.db.execute("INSERT OR IGNORE INTO accounts(chat_id,balance,risk_pct,auto_trade_amount) VALUES(?,10,1,5)", (chat_id,))
        self.db.commit()
        return self.db.execute("SELECT * FROM accounts WHERE chat_id=?", (chat_id,)).fetchone()

    def _price(self, market_id, outcome="BUY", now=None):
        if outcome != "BUY":
            raise ValueError("نوع الصفقة المدعوم هو BUY فقط في تداول Spot.")
        return get_spot_price(str(market_id).strip().upper())

    @_db_serialized
    def buy(self, chat_id, market_id, outcome, amount, now=None, enforce_risk=True, stop_loss=None, max_risk_pct=None):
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
        price = self._price(symbol)
        if max_risk_pct is not None:
            risk_pct = float(max_risk_pct)
            if not math.isfinite(risk_pct) or not 0 < risk_pct <= 1:
                raise ValueError("حد المخاطرة الآلي يجب أن يكون بين 0 و1%.")
            if stop_loss is None or not 0 < float(stop_loss) < price:
                raise ValueError("لا يمكن فتح الصفقة: وقف الخسارة غير صالح لحساب مخاطرة 1%.")
            # Include the simulator's estimated 0.10% entry fee, 0.10% exit fee
            # and 0.05% slippage when calculating the maximum loss per unit.
            loss_fraction = (price - float(stop_loss)) / price + 0.0025
            risk_budget = float(account["balance"]) * risk_pct / 100.0
            risk_limited_stake = risk_budget / loss_fraction
            amount = min(float(amount), risk_limited_stake, float(account["balance"]))
            amount = round(amount, 8)
            if amount <= 0:
                raise ValueError("حجم الصفقة بعد تطبيق حد المخاطرة أصبح صفراً.")
        elif enforce_risk and amount > account["balance"] * account["risk_pct"] / 100:
            raise ValueError(f"المبلغ يتجاوز حد المخاطرة اليدوي {account['risk_pct']:.1f}% من الرصيد.")
        if amount > account["balance"]:
            raise ValueError("الرصيد الافتراضي غير كافٍ")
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

    @_db_serialized
    def _open_positions(self, chat_id):
        return self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN'", (chat_id,)
        ).fetchall()

    @_db_serialized
    def portfolio_balance(self, chat_id):
        return float(self._account(chat_id)["balance"])

    @_db_serialized
    def reserved_wallet_balance(self, chat_id):
        self.db.execute("INSERT OR IGNORE INTO reserved_wallets(chat_id) VALUES(?)", (chat_id,))
        self.db.commit()
        row = self.db.execute(
            "SELECT balance FROM reserved_wallets WHERE chat_id=?", (chat_id,)
        ).fetchone()
        return float(row["balance"])

    @_db_serialized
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

    @_db_serialized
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

    @_db_serialized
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

    @_db_serialized
    def sell(self, chat_id, position_id, now=None, require_net_profit=False):
        row = self.db.execute(
            "SELECT * FROM positions WHERE id=? AND chat_id=? AND status='OPEN'",
            (position_id, chat_id)
        ).fetchone()
        if not row:
            raise KeyError("الصفقة غير موجودة أو مغلقة")
        price = self._price(row["market_id"])
        proceeds = row["shares"] * price
        pnl = proceeds - row["stake"]
        # Conservative paper estimate: 0.10% entry fee + 0.10% exit fee
        # + 0.05% exit slippage. These are estimates, not guaranteed execution costs.
        entry_fee = float(row["stake"]) * 0.001
        exit_fee = proceeds * 0.001
        slippage = proceeds * 0.0005
        net_proceeds = max(0.0, proceeds - entry_fee - exit_fee - slippage)
        pnl = net_proceeds - float(row["stake"])
        if require_net_profit and pnl <= float(row["stake"]) * 0.001:
            raise ValueError("لم يعد هامش الربح الصافي كافياً بعد تقدير الرسوم والانزلاق؛ بقيت الصفقة مفتوحة.")
        self.db.execute("UPDATE accounts SET balance=balance+? WHERE chat_id=?", (net_proceeds, chat_id))
        split_note = ""
        if bool(row["is_auto"]):
            if pnl > 0:
                reserve_part = round(pnl * 0.5, 8)
                compound_part = round(pnl - reserve_part, 8)
                self.db.execute("INSERT OR IGNORE INTO reserved_wallets(chat_id) VALUES(?)", (chat_id,))
                self.db.execute("UPDATE accounts SET balance=balance-?, compound_balance=compound_balance+? WHERE chat_id=?",
                                (reserve_part, compound_part, chat_id))
                self.db.execute("UPDATE reserved_wallets SET balance=balance+? WHERE chat_id=?",
                                (reserve_part, chat_id))
                self.db.execute(
                    "INSERT INTO profit_allocations(chat_id,amount,created_at) VALUES(?,?,?)",
                    (chat_id, pnl, datetime.now(timezone.utc).isoformat())
                )
                split_note = (f"\nتقسيم صافي الربح: {reserve_part:.4f} USDT للمحفظة المحجوزة "
                              f"+ {compound_part:.4f} USDT تُضاف للصفقة الآلية التالية.")
            else:
                self.db.execute("UPDATE accounts SET compound_balance=0 WHERE chat_id=?", (chat_id,))
                split_note = "\nلم يتحقق ربح صافٍ؛ أُوقف التراكم مؤقتاً ولم تُستخدم المحفظة المحجوزة."
        self.db.execute("UPDATE positions SET status='CLOSED',pnl=?,closed_at=? WHERE id=?",
                        (pnl, datetime.now(timezone.utc).isoformat(), position_id))
        self.db.commit()
        return (f"تم إغلاق الصفقة الافتراضية #{position_id}\nسعر Binance عند الإغلاق: {price:.10g} USDT\n"
                f"العائد بعد تقدير الرسوم والانزلاق: {net_proceeds:.2f} USDT\n"
                f"الربح/الخسارة الصافي التقديري: {pnl:+.4f} USDT افتراضية{split_note}")

    @_db_serialized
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

    @_db_serialized
    def dashboard_snapshot(self, chat_id, now=None):
        """Structured paper-only dashboard values for the Telegram Mini App."""
        account = self._account(chat_id)
        wallet = self.reserved_wallet_balance(chat_id)
        opened = self._open_positions(chat_id)
        open_value = 0.0
        unrealized = 0.0
        positions = []
        for row in opened:
            mark = self._price(row["market_id"])
            value = float(row["shares"]) * mark
            pnl = value - float(row["stake"])
            open_value += value
            unrealized += pnl
            positions.append({
                "symbol": row["market_id"], "entry": float(row["entry_price"]),
                "price": float(mark), "stake": float(row["stake"]), "value": round(value, 8), "pnl": round(pnl, 8),
                "stop_loss": float(row["stop_loss"]) if row["stop_loss"] is not None else None,
                "take_profit": float(row["take_profit"]) if row["take_profit"] is not None else None,
                "opened_at": row["created_at"]
            })
        closed = self.db.execute(
            "SELECT COALESCE(SUM(pnl),0) AS pnl, COUNT(*) AS count FROM positions "
            "WHERE chat_id=? AND status='CLOSED'", (chat_id,)
        ).fetchone()
        withdrawn = self.db.execute(
            "SELECT COALESCE(SUM(amount),0) AS amount FROM profit_withdrawals WHERE chat_id=?",
            (chat_id,)
        ).fetchone()["amount"]
        allocated = self.db.execute(
            "SELECT COALESCE(SUM(amount),0) AS amount FROM profit_allocations WHERE chat_id=?",
            (chat_id,)
        ).fetchone()["amount"]
        realized = float(closed["pnl"])
        available_profit = max(0.0, realized - float(withdrawn) - float(allocated))
        today = (now or datetime.now(timezone.utc)).date().isoformat()
        daily = self.db.execute(
            "SELECT COALESCE(SUM(pnl),0) AS pnl FROM positions "
            "WHERE chat_id=? AND status='CLOSED' AND closed_at LIKE ?",
            (chat_id, today + "%")
        ).fetchone()["pnl"]
        cash = float(account["balance"])
        return {
            "currency": "USDT", "cash_balance": round(cash, 8),
            "reserved_balance": round(wallet, 8), "open_value": round(open_value, 8),
            "equity": round(cash + wallet + open_value, 8),
            "realized_pnl": round(realized, 8), "unrealized_pnl": round(unrealized, 8),
            "total_pnl": round(realized + unrealized, 8),
            "daily_realized_pnl": round(float(daily), 8),
            "withdrawable_profit": round(available_profit, 8),
            "compound_bonus": round(float(account["compound_balance"]), 8),
            "next_auto_trade_amount": round(float(account["auto_trade_amount"]) + float(account["compound_balance"]), 8),
            "closed_trades": int(closed["count"]), "open_trades": len(opened),
            "paused": bool(account["paused"]), "auto_trade_amount": round(float(account["auto_trade_amount"]), 8), "positions": positions
        }

    @_db_serialized
    def withdraw_profit_percent(self, chat_id, percent):
        """Move a percentage of unwithdrawn net realized paper profit to reserve."""
        percent = float(percent)
        if percent not in (10, 25, 50, 100):
            raise ValueError("اختر نسبة 10 أو 25 أو 50 أو 100 فقط.")
        self._account(chat_id)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            realized = self.db.execute(
                "SELECT COALESCE(SUM(pnl),0) AS pnl FROM positions "
                "WHERE chat_id=? AND status='CLOSED'", (chat_id,)
            ).fetchone()["pnl"]
            withdrawn = self.db.execute(
                "SELECT COALESCE(SUM(amount),0) AS amount FROM profit_withdrawals WHERE chat_id=?",
                (chat_id,)
            ).fetchone()["amount"]
            allocated = self.db.execute(
                "SELECT COALESCE(SUM(amount),0) AS amount FROM profit_allocations WHERE chat_id=?",
                (chat_id,)
            ).fetchone()["amount"]
            available_profit = max(0.0, float(realized) - float(withdrawn) - float(allocated))
            amount = round(available_profit * percent / 100.0, 8)
            if amount <= 0:
                raise ValueError("لا توجد أرباح صافية محققة متاحة للسحب حالياً.")
            account = self.db.execute(
                "SELECT balance FROM accounts WHERE chat_id=?", (chat_id,)
            ).fetchone()
            if amount > float(account["balance"]) + 1e-8:
                raise ValueError("الرصيد النقدي المتاح أقل من الأرباح المطلوب تحويلها.")
            timestamp = datetime.now(timezone.utc).isoformat()
            self.db.execute("INSERT OR IGNORE INTO reserved_wallets(chat_id) VALUES(?)", (chat_id,))
            self.db.execute("UPDATE accounts SET balance=balance-? WHERE chat_id=?", (amount, chat_id))
            self.db.execute("UPDATE reserved_wallets SET balance=balance+? WHERE chat_id=?", (amount, chat_id))
            self.db.execute(
                "INSERT INTO profit_withdrawals(chat_id,amount,created_at) VALUES(?,?,?)",
                (chat_id, amount, timestamp)
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {"withdrawn": amount, "percent": percent,
                "trading_balance": self.portfolio_balance(chat_id),
                "wallet_balance": self.reserved_wallet_balance(chat_id)}

    @_db_serialized
    def set_risk(self, chat_id, pct):
        if not 0.1 <= pct <= 10:
            raise ValueError("اختر نسبة بين 0.1% و10%.")
        self._account(chat_id)
        self.db.execute("UPDATE accounts SET risk_pct=? WHERE chat_id=?", (pct, chat_id))
        self.db.commit()
        return f"تم ضبط الحد الأقصى للصفقة الافتراضية على {pct:.1f}%."

    @_db_serialized
    def set_auto_trade_amount(self, chat_id, amount):
        """Set the user-chosen stake for each newly opened automatic paper trade."""
        amount = float(amount)
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("أدخل مبلغاً أكبر من صفر.")
        amount = round(amount, 8)
        account = self._account(chat_id)
        if amount > float(account["balance"]):
            raise ValueError("المبلغ أكبر من الرصيد النقدي المتاح حالياً.")
        self.db.execute("UPDATE accounts SET auto_trade_amount=? WHERE chat_id=?", (amount, chat_id))
        self.db.commit()
        return amount

    @_db_serialized
    def set_auto_enabled(self, chat_id, enabled):
        self._account(chat_id)
        self.db.execute("UPDATE accounts SET auto_enabled=? WHERE chat_id=?", (int(bool(enabled)), chat_id))
        self.db.commit()

    @_db_serialized
    def has_open_auto_positions(self, chat_id):
        row = self.db.execute(
            "SELECT 1 FROM positions WHERE chat_id=? AND status='OPEN' AND is_auto=1 LIMIT 1",
            (chat_id,)
        ).fetchone()
        return row is not None

    @_db_serialized
    def enabled_auto_accounts(self):
        return [int(row["chat_id"]) for row in self.db.execute(
            "SELECT DISTINCT a.chat_id FROM accounts a LEFT JOIN positions p "
            "ON p.chat_id=a.chat_id AND p.status='OPEN' AND p.is_auto=1 "
            "WHERE a.auto_enabled=1 OR p.id IS NOT NULL"
        ).fetchall()]

    @_db_serialized
    def auto_cycle(self, chat_id):
        """One paper-only scan/manage cycle. Existing positions stay protected while paused."""
        from crypto_scanner import scan_market, get_spot_price

        account = self._account(chat_id)
        events = []
        open_auto = self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN' AND is_auto=1",
            (chat_id,)
        ).fetchall()

        # Manage protective exits before checking the pause flag.
        for position in open_auto:
            try:
                price = get_spot_price(position["market_id"])
            except Exception:
                continue
            stop = position["stop_loss"]
            target = position["take_profit"]
            gross = float(position["shares"]) * price
            estimated_net = gross - (float(position["stake"]) * 0.001) - (gross * 0.0015) - float(position["stake"])
            reason = "وقف الخسارة" if stop is not None and price <= stop else (
                "هدف الربح الصافي" if target is not None and price >= target and estimated_net > float(position["stake"]) * 0.001 else None
            )
            if reason:
                result = self.sell(
                    chat_id, int(position["id"]),
                    require_net_profit=(reason == "هدف الربح الصافي")
                )
                events.append(f"🛡️ إغلاق آلي افتراضي #{position['id']} ({reason}).\n{result}")

        account = self._account(chat_id)
        if not account["auto_enabled"] or account["paused"]:
            return events

        current = self.db.execute(
            "SELECT market_id FROM positions WHERE chat_id=? AND status='OPEN'",
            (chat_id,)
        ).fetchall()
        open_symbols = {row["market_id"] for row in current}

        results, errors = scan_market()
        candidates = sorted(
            (row for row in results
             if row.get("signal") == "شراء محتمل"
             and float(row.get("score", 0)) >= 75
             and float(row.get("quote_volume", 0)) >= 5_000_000
             and row.get("stop_loss") is not None
             and len(row.get("targets", [])) >= 2),
            key=lambda row: (float(row.get("score", 0)), float(row.get("quote_volume", 0))),
            reverse=True
        )
        # Rotate one profitable automatic position into an exceptional new signal.
        # The score is a technical heuristic, not a probability or a profit guarantee.
        open_auto = self.db.execute(
            "SELECT * FROM positions WHERE chat_id=? AND status='OPEN' AND is_auto=1",
            (chat_id,)
        ).fetchall()
        best_candidate = candidates[0] if candidates else None
        hold_for_current_trade = False
        if best_candidate and float(best_candidate.get("score", 0)) >= 98:
            next_symbol = str(best_candidate["symbol"]).upper()
            if next_symbol not in open_symbols:
                profitable = []
                for position in open_auto:
                    if position["market_id"] == next_symbol:
                        continue
                    try:
                        mark = get_spot_price(position["market_id"])
                        gross = float(position["shares"]) * mark
                        net_pnl = gross - float(position["stake"]) * 0.001 - gross * 0.0015 - float(position["stake"])
                        # Rotate only when estimated net proceeds remain positive after fees/slippage.
                        if net_pnl > float(position["stake"]) * 0.001:
                            profitable.append((net_pnl, position))
                    except Exception:
                        continue
                if profitable:
                    _, position_to_rotate = max(profitable, key=lambda item: item[0])
                    try:
                        closed_message = self.sell(
                            chat_id, int(position_to_rotate["id"]), require_net_profit=True
                        )
                        events.append(
                            f"🔄 تدوير ذكي: أُغلقت الصفقة الافتراضية "
                            f"#{position_to_rotate['id']} ({position_to_rotate['market_id']}) "
                            f"بعد تحقق هامش ربح موجب، لإفساح المجال لفرصة "
                            f"{next_symbol} بدرجة {float(best_candidate['score']):.1f}/100.\n"
                            f"{closed_message}"
                        )
                        current = self.db.execute(
                            "SELECT market_id FROM positions WHERE chat_id=? AND status='OPEN'",
                            (chat_id,)
                        ).fetchall()
                        open_symbols = {row["market_id"] for row in current}
                        account = self._account(chat_id)
                    except Exception:
                        # Never let a failed rotation close interrupt protective management.
                        hold_for_current_trade = True
                elif open_auto:
                    hold_for_current_trade = True
                    events.append(
                        f"⏳ ظهرت فرصة {next_symbol} بدرجة {float(best_candidate['score']):.1f}/100، "
                        "لكن لا توجد صفقة حالية تحقق هامش ربح صافٍ آمن. تستمر الصفقة الفاعلة أولاً دون إغلاق."
                    )

        if hold_for_current_trade:
            return events

        # Keep automatic trading strictly to one open paper position per account.
        # Existing positions are managed by their protective exits above; never
        # open another position until every prior automatic position is closed.
        remaining_auto = self.db.execute(
            "SELECT 1 FROM positions WHERE chat_id=? AND status='OPEN' AND is_auto=1 LIMIT 1",
            (chat_id,)
        ).fetchone()
        if remaining_auto:
            return events

        # Select only the highest-ranked eligible opportunity for this cycle.
        for candidate in candidates[:1]:
            symbol = str(candidate["symbol"]).upper()
            if symbol in open_symbols:
                continue
            balance = self.portfolio_balance(chat_id)
            compound_bonus = float(account["compound_balance"])
            stake = round(float(account["auto_trade_amount"]) + compound_bonus, 8)
            if stake <= 0 or stake > balance:
                events.append(
                    f"⏸️ لم تُفتح صفقة {symbol}: المبلغ الذي حددته ({stake:.2f} USDT) "
                    f"أكبر من الرصيد المتاح ({balance:.2f} USDT). خفّض حجم الصفقة من لوحة التداول."
                )
                break
            try:
                message = self.buy(
                    chat_id, symbol, "BUY", stake, enforce_risk=False,
                    stop_loss=float(candidate["stop_loss"]), max_risk_pct=1.0
                )
                opened_row = self.db.execute(
                    "SELECT stake FROM positions WHERE chat_id=? AND market_id=? AND status='OPEN' ORDER BY id DESC LIMIT 1",
                    (chat_id, symbol)
                ).fetchone()
                actual_stake = float(opened_row["stake"]) if opened_row else stake
                row = self.db.execute(
                    "SELECT id FROM positions WHERE chat_id=? AND market_id=? AND status='OPEN' "
                    "ORDER BY id DESC LIMIT 1", (chat_id, symbol)
                ).fetchone()
                if row:
                    self.db.execute(
                        "UPDATE positions SET stop_loss=?,take_profit=?,is_auto=1 WHERE id=?",
                        (float(candidate["stop_loss"]), float(candidate["targets"][1]), int(row["id"]))
                    )
                    self.db.execute("UPDATE accounts SET compound_balance=0 WHERE chat_id=?", (chat_id,))
                    self.db.commit()
                    account = self._account(chat_id)
                    open_symbols.add(symbol)
                    events.append(
                        f"🤖 فتح آلي افتراضي #{row['id']} — {symbol}\n"
                        f"الدرجة الفنية: {float(candidate['score']):.1f}/100\n"
                        f"حجم الصفقة بعد حد المخاطرة 1%: {actual_stake:.2f} USDT افتراضية\n"
                        f"وقف الخسارة: {float(candidate['stop_loss']):.8g}\n"
                        f"هدف الربح: {float(candidate['targets'][1]):.8g}\n{message}"
                    )
            except Exception:
                # A single unavailable market must not interrupt the remaining cycle.
                continue
        if not candidates and errors:
            events.append(f"تعذر تحليل {len(errors)} زوجاً في هذه الدورة؛ لم تُفتح صفقات جديدة.")
        return events

    @_db_serialized
    def set_paused(self, chat_id, paused):
        self._account(chat_id)
        self.db.execute("UPDATE accounts SET paused=? WHERE chat_id=?", (int(paused), chat_id))
        self.db.commit()

    @_db_serialized
    def reset(self, chat_id):
        self.db.execute("DELETE FROM positions WHERE chat_id=?", (chat_id,))
        self.db.execute(
            "INSERT INTO accounts(chat_id,balance,risk_pct,auto_trade_amount,paused) VALUES(?,10,1,1,0) "
            "ON CONFLICT(chat_id) DO UPDATE SET balance=10,risk_pct=1,auto_trade_amount=1,paused=0,compound_balance=0",
            (chat_id,)
        )
        self.db.commit()
