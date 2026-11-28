package com.aicryptohunter

import android.app.Activity
import android.os.Bundle
import android.graphics.Color
import android.view.Gravity
import android.widget.LinearLayout
import android.widget.TextView

class MainActivity : Activity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val layout = LinearLayout(this)
        layout.orientation = LinearLayout.VERTICAL
        layout.setPadding(30, 40, 30, 30)
        layout.setBackgroundColor(Color.rgb(12, 18, 30))

        fun addText(
            value: String,
            size: Float,
            color: Int
        ) {
            val text = TextView(this)
            text.text = value
            text.textSize = size
            text.setTextColor(color)
            text.gravity = Gravity.CENTER
            text.setPadding(10, 25, 10, 25)
            layout.addView(text)
        }

        addText(
            "AI CRYPTO HUNTER",
            28f,
            Color.GREEN
        )

        addText(
            "الصياد الذكي للعملات الرقمية",
            20f,
            Color.WHITE
        )

        addText(
            "لوحة مراقبة السوق",
            22f,
            Color.CYAN
        )

        addText(
            "BTC  |  ETH  |  BNB",
            18f,
            Color.WHITE
        )

        addText(
            "سيتم عرض الأسعار والإشارات هنا",
            16f,
            Color.LTGRAY
        )

        addText(
            "AI Market Scanner",
            20f,
            Color.GREEN
        )

        addText(
            "تحليل السوق قيد التجهيز",
            16f,
            Color.WHITE
        )

        setContentView(layout)
    }
}
