package com.hedremo.jarvisremote

import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import androidx.lifecycle.lifecycleScope
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

class SwiggySheet(private val activity: MainActivity) {
    private val dialog = BottomSheetDialog(activity)
    private val body = column()
    private val status = TextView(activity)
    private val service = Spinner(activity)
    private val tool = Spinner(activity)
    private val form = column()
    private val result = column()
    private val fields = linkedMapOf<String, Pair<String, EditText>>()
    private val services = listOf("food", "instamart", "dineout", "scenes")
    private var tools = JSONArray()
    private var latestRevision = -1

    fun show() {
        body.setPadding(32, 24, 32, 32)
        body.addView(TextView(activity).apply { text = "Swiggy"; textSize = 23f; setTextColor(0xffffa361.toInt()) })
        listOf(status, service, tool, form, button("Run action", ::submit), result).forEach { body.addView(it) }
        options(service, listOf("Food", "Instamart", "Dineout", "Scenes")) { index ->
            val server = services[index]
            request(JSONObject().put("action", "catalog").put("server", server)) { response ->
                if (service.selectedItemPosition != index) return@request
                tools = response.optJSONArray("tools") ?: JSONArray()
                options(tool, (0 until tools.length()).map { display(tools.getJSONObject(it).getString("name")) }) { renderForm() }
                renderForm()
            }
        }
        dialog.setContentView(ScrollView(activity).apply { addView(body) })
        dialog.show()
        val poll = activity.lifecycleScope.launch {
            while (isActive && dialog.isShowing) {
                runCatching { NetworkManager.swiggy(JSONObject().put("action", "status")) }
                    .onSuccess { reply ->
                        reply.optJSONObject("shopping")?.let(::update)
                        if (reply.optJSONObject("status")?.optBoolean("connected") != true) {
                            status.text = "Connect Swiggy in VESPER Settings on the PC."
                        }
                    }.onFailure { status.text = "Could not reach the paired VESPER PC." }
                delay(1250)
            }
        }
        dialog.setOnDismissListener { poll.cancel() }
    }

    private fun column() = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL }
    private fun display(text: String) = text.replace('_', ' ').replace('.', ' ')

    private fun options(spinner: Spinner, values: List<String>, select: (Int) -> Unit) {
        spinner.adapter = ArrayAdapter(activity, android.R.layout.simple_spinner_dropdown_item, values)
        spinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                select(position)
            }
        }
    }

    private fun renderForm() {
        form.removeAllViews()
        fields.clear()
        val schema = tools.optJSONObject(tool.selectedItemPosition)?.optJSONObject("inputSchema") ?: return
        val properties = schema.optJSONObject("properties") ?: return
        for (key in properties.keys()) {
            val type = properties.optJSONObject(key)?.optString("type").orEmpty()
            val input = EditText(activity).apply { hint = display(key); maxLines = if (type in listOf("object", "array")) 3 else 1 }
            form.addView(input)
            fields[key] = type to input
        }
    }

    private fun submit() {
        val name = tools.optJSONObject(tool.selectedItemPosition)?.optString("name") ?: return
        val arguments = JSONObject()
        try {
            for ((key, field) in fields) {
                val text = field.second.text.toString().trim()
                if (text.isEmpty()) continue
                arguments.put(key, if (field.first in listOf("object", "array", "boolean", "number", "integer"))
                    JSONTokener(text).nextValue() else text)
            }
        } catch (_: Exception) {
            status.text = "Check the numbers and JSON fields."
            return
        }
        request(JSONObject().put("action", "call").put("server", services[service.selectedItemPosition])
            .put("tool", name).put("arguments", arguments))
    }

    private fun update(shopping: JSONObject) {
        val revision = shopping.optInt("revision")
        if (revision == latestRevision) return
        latestRevision = revision
        status.text = shopping.optString("error").ifBlank { display(shopping.optString("event").removePrefix("shopping.")) }
        result.removeAllViews()
        shopping.optJSONObject("confirmation")?.let { approval ->
            result.addView(TextView(activity).apply { text = "Review " + display(approval.optString("tool")); textSize = 18f })
            renderValue(approval.optJSONObject("arguments"))
            renderValue(approval.optJSONObject("cart"))
            listOf(true, false).forEach { accepted ->
                result.addView(button(if (accepted) "Confirm with Swiggy" else "Cancel") {
                    request(JSONObject().put("action", "confirm").put("approval_id", approval.optString("id")).put("accepted", accepted))
                })
            }
        } ?: renderValue(shopping.opt("result"))
    }

    private fun renderValue(value: Any?, field: String = "") {
        if (value == null || value == JSONObject.NULL || field.matches(Regex("(?i).*token.*|.*secret.*|.*html.*"))) return
        when (value) {
            is JSONObject -> for (key in value.keys()) renderValue(value.opt(key), key)
            is JSONArray -> for (index in 0 until minOf(value.length(), 40)) renderValue(value.opt(index), field)
            else -> {
                val textValue = value.toString()
                val uri = Uri.parse(textValue)
                val swiggyHttps = uri.scheme == "https" && uri.userInfo == null &&
                    (uri.host == "swiggy.com" || uri.host?.endsWith(".swiggy.com") == true)
                if (swiggyHttps && field.matches(Regex("(?i).*?(image|photo|thumbnail|qr).*"))) {
                    val image = ImageView(activity).apply {
                        adjustViewBounds = true
                        contentDescription = display(field)
                        maxHeight = (150 * resources.displayMetrics.density).toInt()
                    }
                    result.addView(image)
                    activity.lifecycleScope.launch {
                        runCatching { NetworkManager.swiggyImage(textValue) }.getOrNull()?.let(image::setImageBitmap)
                    }
                } else if (field.contains("upi", true) && (uri.scheme == "upi" && uri.host == "pay" || swiggyHttps)) {
                    result.addView(button("Open payment authorization") {
                        runCatching { activity.startActivity(Intent(Intent.ACTION_VIEW, uri)) }
                            .onFailure { status.text = "No payment app opened this authorization." }
                    })
                } else {
                    result.addView(TextView(activity).apply {
                        text = if (field.isBlank()) textValue else display(field) + "  " + textValue
                        setPadding(0, 3, 0, 3)
                    })
                }
            }
        }
    }

    private fun button(label: String, action: () -> Unit) = Button(activity).apply {
        text = label
        setOnClickListener { action() }
    }

    private fun request(payload: JSONObject, onSuccess: (JSONObject) -> Unit = {}) {
        activity.lifecycleScope.launch {
            runCatching { NetworkManager.swiggy(payload) }
                .onSuccess(onSuccess)
                .onFailure { status.text = it.message ?: "Swiggy request failed." }
        }
    }
}
