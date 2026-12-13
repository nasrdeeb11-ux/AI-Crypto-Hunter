package com.aicryptohunter

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.DecimalFormat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit

class MainActivity : Activity() {
    private val bg = Color.rgb(12, 18, 30)
    private val panel = Color.rgb(23, 32, 48)
    private val green = Color.rgb(0, 230, 80)
    private val cyan = Color.rgb(0, 220, 225)
    private val white = Color.WHITE
    private val muted = Color.LTGRAY
    private val mainHandler = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadScheduledExecutor()
    private val scannerPool = Executors.newFixedThreadPool(5)
    private val marketSymbols = listOf(
        "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT",
        "ADAUSDT", "DOGEUSDT", "TRXUSDT", "AVAXUSDT", "DOTUSDT",
        "LINKUSDT", "SHIBUSDT", "LTCUSDT", "BCHUSDT", "UNIUSDT",
        "NEARUSDT", "APTUSDT", "ICPUSDT", "ETCUSDT", "FILUSDT",
        "ATOMUSDT", "ARBUSDT", "OPUSDT", "INJUSDT", "SUIUSDT",
        "SEIUSDT", "TIAUSDT", "RENDERUSDT", "AAVEUSDT", "MKRUSDT",
        "XLMUSDT", "HBARUSDT", "VETUSDT", "ALGOUSDT", "EOSUSDT",
        "THETAUSDT", "GRTUSDT", "MANAUSDT", "SANDUSDT", "AXSUSDT",
        "FLOWUSDT", "EGLDUSDT", "KAVAUSDT", "CRVUSDT", "COMPUSDT",
        "SNXUSDT", "DYDXUSDT", "FETUSDT", "RUNEUSDT", "JUPUSDT"
    )
    private val symbols = marketSymbols
    private val signalViews = mutableMapOf<String, TextView>()
    private lateinit var marketContainer: LinearLayout
    private lateinit var statusView: TextView
    private lateinit var updatedView: TextView
    private lateinit var refreshButton: Button
    @Volatile private var loading = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = bg
        window.navigationBarColor = bg
        buildScreen()
        refreshMarket()
        worker.scheduleWithFixedDelay({ refreshMarket() }, 60, 60, TimeUnit.SECONDS)
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            setFitsSystemWindows(true)
            setOnApplyWindowInsetsListener { view, insets ->
                view.setPadding(dp(16), insets.systemWindowInsetTop + dp(8), dp(16), insets.systemWindowInsetBottom + dp(8))
                insets
            }
        }
        val scroll = ScrollView(this).apply { clipToPadding = false }
        val content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        content.addView(label("AI CRYPTO HUNTER", 25f, green, true))
        content.addView(label("الصياد الذكي للعملات الرقمية", 20f, white, true))
        content.addView(label("لوحة مراقبة السوق الحية", 21f, cyan, true))

        statusView = label("جارٍ الاتصال ببيانات السوق...", 14f, muted, false)
        content.addView(statusView)
        content.addView(sectionTitle("أسعار السوق — أفضل 50 زوج USDT"))
        content.addView(label("بيانات عامة من Binance Spot", 12f, muted, false))

        marketContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(marketContainer)

        content.addView(sectionTitle("AI Market Scanner — التحليل الفني"))
        content.addView(label("فحص فني لجميع أزواج USDT الخمسين باستخدام EMA 9/21 و RSI 14 على إطار الساعة.", 13f, muted, false))
        symbols.forEach { symbol ->
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(14), dp(10), dp(14), dp(10))
                setBackgroundColor(panel)
            }
            row.addView(label(symbol, 16f, white, true))
            val signal = label("بانتظار التحليل...", 15f, cyan, true)
            signalViews[symbol] = signal
            row.addView(signal)
            content.addView(row, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(5), 0, dp(5)) })
        }

        updatedView = label("آخر تحديث: --", 12f, muted, false)
        content.addView(updatedView)
        content.addView(label(
            "تنبيه: هذه مؤشرات فنية تعليمية وليست توصية استثمارية. لا ينفذ التطبيق صفقات حقيقية ولا يحتاج مفاتيح API لعرض الأسعار العامة.",
            12f, muted, false
        ))

        refreshButton = Button(this).apply {
            text = "تحديث الأسعار والتحليل"
            setOnClickListener { refreshMarket() }
        }
        content.addView(refreshButton)
        scroll.addView(content)
        root.addView(scroll, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.MATCH_PARENT
        ))
        setContentView(root)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun label(value: String, size: Float, color: Int, bold: Boolean): TextView =
        TextView(this).apply {
            text = value
            textSize = size
            setTextColor(color)
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(9), dp(8), dp(9))
            if (bold) setTypeface(typeface, Typeface.BOLD)
        }

    private fun sectionTitle(value: String): TextView =
        label(value, 18f, green, true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(18), dp(8), dp(8))
        }

    private fun refreshMarket() {
        if (loading || isFinishing) return
        loading = true
        mainHandler.post {
            statusView.text = "جارٍ جلب بيانات السوق من Binance..."
            refreshButton.isEnabled = false
        }
        worker.execute {
            try {
                val market = fetchMarketPrices()
                val snapshots = symbols.map { symbol ->
                    CompletableFuture.supplyAsync({ fetchSnapshot(symbol) }, scannerPool)
                }.map { it.join() }
                mainHandler.post {
                    marketContainer.removeAllViews()
                    market.forEach { item ->
                        val card = LinearLayout(this).apply {
                            orientation = LinearLayout.VERTICAL
                            setPadding(dp(12), dp(7), dp(12), dp(7))
                            setBackgroundColor(panel)
                        }
                        card.addView(label(item.first, 15f, cyan, true))
                        card.addView(label("السعر: ${item.second.first} USDT", 17f, white, true))
                        val change = label("تغير 24 ساعة: ${item.second.second}", 13f,
                            if (item.second.third >= 0) green else Color.rgb(255, 95, 95), true)
                        card.addView(change)
                        marketContainer.addView(card, LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT,
                            LinearLayout.LayoutParams.WRAP_CONTENT
                        ).apply { setMargins(0, dp(3), 0, dp(3)) })
                    }
                    snapshots.forEach { s ->
                        signalViews[s.symbol]?.text = s.signal
                        signalViews[s.symbol]?.setTextColor(
                            when {
                                s.signal.startsWith("مراقبة شراء") -> green
                                s.signal.startsWith("مراقبة بيع") -> Color.rgb(255, 110, 110)
                                else -> cyan
                            }
                        )
                    }
                    val buyCount = snapshots.count { it.signal.startsWith("مراقبة شراء") }
                    val sellCount = snapshots.count { it.signal.startsWith("مراقبة بيع") }\n                    statusView.text = "متصل — ${market.size} زوجاً | فُحص ${snapshots.size} | شراء محتمل: $buyCount | بيع محتمل: $sellCount"
                    updatedView.text = "آخر تحديث: " + SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date())
                    refreshButton.isEnabled = true
                    loading = false
                }
            } catch (e: Exception) {
                mainHandler.post {
                    statusView.text = "تعذر تحديث البيانات: ${e.message ?: "تحقق من الاتصال"}"
                    updatedView.text = "سيُعاد التحديث تلقائياً خلال دقيقة."
                    refreshButton.isEnabled = true
                    loading = false
                }
            }
        }
    }

    private fun fetchMarketPrices(): List<Pair<String, Triple<String, String, Double>>> {
        val all = JSONArray(getText("https://data-api.binance.vision/api/v3/ticker/24hr"))
        val bySymbol = mutableMapOf<String, JSONObject>()
        for (i in 0 until all.length()) {
            val item = all.getJSONObject(i)
            bySymbol[item.optString("symbol")] = item
        }
        val format = DecimalFormat("#,##0.########")
        return marketSymbols.mapNotNull { symbol ->
            val item = bySymbol[symbol] ?: return@mapNotNull null
            val price = item.getString("lastPrice").toDouble()
            val change = item.getString("priceChangePercent").toDouble()
            symbol to Triple(format.format(price), String.format(Locale.US, "%+.2f%%", change), change)
        }
    }

    private data class Snapshot(val symbol: String, val signal: String)

    private fun fetchSnapshot(symbol: String): Snapshot {
        return try {
            val candles = JSONArray(getText(
                "https://data-api.binance.vision/api/v3/klines?symbol=$symbol&interval=1h&limit=100"
            ))
            val closes = (0 until candles.length()).map { candles.getJSONArray(it).getString(4).toDouble() }
            if (closes.size < 22) return Snapshot(symbol, "بيانات غير كافية للتحليل")
            val ema9 = ema(closes, 9)
            val ema21 = ema(closes, 21)
            val rsi = rsi(closes, 14)
            val signal = when {
                ema9 > ema21 && rsi in 50.0..68.0 ->
                    "مراقبة شراء محتملة | EMA9 أعلى من EMA21 | RSI ${"%.1f".format(Locale.US, rsi)}"
                ema9 < ema21 && rsi in 32.0..50.0 ->
                    "مراقبة بيع محتملة | EMA9 أدنى من EMA21 | RSI ${"%.1f".format(Locale.US, rsi)}"
                else -> "انتظار — لا توجد إشارة واضحة | RSI ${"%.1f".format(Locale.US, rsi)}"
            }
            Snapshot(symbol, signal)
        } catch (e: Exception) {
            Snapshot(symbol, "تعذر تحليل هذا الزوج — ستتم المحاولة لاحقاً")
        }
    }

    private fun getText(address: String): String {
        val connection = (URL(address).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15000
            readTimeout = 15000
            setRequestProperty("Accept", "application/json")
        }
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream.bufferedReader().use { it.readText() }
            if (code !in 200..299) throw IllegalStateException("HTTP $code")
            return body
        } finally {
            connection.disconnect()
        }
    }

    private fun ema(values: List<Double>, period: Int): Double {
        val alpha = 2.0 / (period + 1.0)
        return values.drop(1).fold(values.first()) { acc, value -> alpha * value + (1 - alpha) * acc }
    }

    private fun rsi(values: List<Double>, period: Int): Double {
        val changes = values.zipWithNext { a, b -> b - a }.takeLast(period)
        val gains = changes.filter { it > 0 }.sum() / period
        val losses = -changes.filter { it < 0 }.sum() / period
        if (losses == 0.0) return 100.0
        val rs = gains / losses
        return 100.0 - (100.0 / (1.0 + rs))
    }

    override fun onDestroy() {
        worker.shutdownNow()
        scannerPool.shutdownNow()
        super.onDestroy()
    }
}
