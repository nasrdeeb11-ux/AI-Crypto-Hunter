package com.aicryptohunter

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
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
    private val symbols = listOf("BTCUSDT", "ETHUSDT", "BNBUSDT")
    private val priceViews = mutableMapOf<String, TextView>()
    private val changeViews = mutableMapOf<String, TextView>()
    private val signalViews = mutableMapOf<String, TextView>()
    private lateinit var statusView: TextView
    private lateinit var updatedView: TextView
    private lateinit var refreshButton: Button
    @Volatile private var loading = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildScreen()
        refreshMarket()
        worker.scheduleWithFixedDelay({ refreshMarket() }, 60, 60, TimeUnit.SECONDS)
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(20, 24, 20, 24)
            setBackgroundColor(bg)
        }
        val scroll = ScrollView(this)
        val content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        content.addView(label("AI CRYPTO HUNTER", 27f, green, true))
        content.addView(label("الصياد الذكي للعملات الرقمية", 20f, white, true))
        content.addView(label("لوحة مراقبة السوق الحية", 21f, cyan, true))

        statusView = label("جارٍ الاتصال ببيانات السوق...", 14f, muted, false)
        statusView.gravity = Gravity.CENTER
        content.addView(statusView)

        content.addView(sectionTitle("أسعار السوق — Binance Spot"))
        symbols.forEach { symbol ->
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(18, 12, 18, 12)
                setBackgroundColor(panel)
            }
            card.addView(label(symbol, 18f, cyan, true))
            val price = label("السعر: --", 20f, white, true)
            val change = label("تغير 24 ساعة: --", 14f, muted, false)
            priceViews[symbol] = price
            changeViews[symbol] = change
            card.addView(price)
            card.addView(change)
            val params = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 8, 0, 8) }
            content.addView(card, params)
        }

        content.addView(sectionTitle("AI Market Scanner — تحليل فني أولي"))
        content.addView(label("إشارات تعليمية مبنية على EMA 9/21 و RSI 14 على إطار الساعة.", 13f, muted, false))
        symbols.forEach { symbol ->
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(14, 10, 14, 10)
                setBackgroundColor(panel)
            }
            row.addView(label(symbol, 16f, white, true))
            val signal = label("بانتظار التحليل...", 15f, cyan, true)
            signalViews[symbol] = signal
            row.addView(signal)
            content.addView(row, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 5, 0, 5) })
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
        root.addView(scroll)
        setContentView(root)
    }

    private fun label(value: String, size: Float, color: Int, bold: Boolean): TextView =
        TextView(this).apply {
            text = value
            textSize = size
            setTextColor(color)
            gravity = Gravity.CENTER
            setPadding(8, 10, 8, 10)
            if (bold) setTypeface(typeface, Typeface.BOLD)
        }

    private fun sectionTitle(value: String): TextView =
        label(value, 18f, green, true).apply {
            gravity = Gravity.CENTER
            setPadding(8, 18, 8, 8)
        }

    private fun refreshMarket() {
        if (loading || isFinishing) return
        loading = true
        mainHandler.post {
            statusView.text = "جارٍ جلب الأسعار والشموع من Binance..."
            refreshButton.isEnabled = false
        }
        worker.execute {
            try {
                val snapshots = symbols.map { fetchSnapshot(it) }
                mainHandler.post {
                    snapshots.forEach { s ->
                        priceViews[s.symbol]?.text = "السعر: " + String.format(Locale.US, "%,.4f USDT", s.price)
                        changeViews[s.symbol]?.text = "تغير 24 ساعة: " +
                            String.format(Locale.US, "%+.2f%%", s.change24h)
                        changeViews[s.symbol]?.setTextColor(if (s.change24h >= 0) green else Color.rgb(255, 95, 95))
                        signalViews[s.symbol]?.text = s.signal
                        signalViews[s.symbol]?.setTextColor(
                            when {
                                s.signal.startsWith("مراقبة شراء") -> green
                                s.signal.startsWith("مراقبة بيع") -> Color.rgb(255, 110, 110)
                                else -> cyan
                            }
                        )
                    }
                    statusView.text = "متصل — بيانات عامة من Binance Spot"
                    updatedView.text = "آخر تحديث: " + SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date())
                    refreshButton.isEnabled = true
                    loading = false
                }
            } catch (e: Exception) {
                mainHandler.post {
                    statusView.text = "تعذر جلب البيانات: ${e.message ?: "تحقق من الاتصال"}"
                    updatedView.text = "سيُعاد التحديث تلقائياً خلال دقيقة."
                    refreshButton.isEnabled = true
                    loading = false
                }
            }
        }
    }

    private data class Snapshot(
        val symbol: String,
        val price: Double,
        val change24h: Double,
        val signal: String
    )

    private fun fetchSnapshot(symbol: String): Snapshot {
        val ticker = JSONObject(getText("https://data-api.binance.vision/api/v3/ticker/24hr?symbol=$symbol"))
        val price = ticker.getString("lastPrice").toDouble()
        val change = ticker.getString("priceChangePercent").toDouble()
        val candles = JSONArray(getText(
            "https://data-api.binance.vision/api/v3/klines?symbol=$symbol&interval=1h&limit=100"
        ))
        val closes = (0 until candles.length()).map { candles.getJSONArray(it).getString(4).toDouble() }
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
        return Snapshot(symbol, price, change, signal)
    }

    private fun getText(address: String): String {
        val connection = (URL(address).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 10000
            readTimeout = 10000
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
        super.onDestroy()
    }
}
