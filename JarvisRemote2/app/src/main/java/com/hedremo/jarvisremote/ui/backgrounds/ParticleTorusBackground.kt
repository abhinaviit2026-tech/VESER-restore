package com.hedremo.jarvisremote.ui.backgrounds

import android.app.ActivityManager
import android.content.Context
import android.graphics.RenderEffect
import android.graphics.Shader
import android.os.Build
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asComposeRenderEffect
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.runtime.withFrameNanos
import kotlin.math.acos
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

/**
 * Ports the 4D Clifford Torus stereographic projection from dna_repare_3.jsx to a
 * CPU-driven Compose Canvas particle field (bloom approximated via RenderEffect blur).
 * Particle count is far below the JSX's 20,000 GPU-instanced points since this runs
 * per-frame on the CPU here.
 */
private const val GOLDEN_RATIO = 1.61803398875
private const val SCALE = 45f
private const val BREATH_SPEED = 1.2f
private const val COMPLEXITY = 12f
private const val PROJECTION_DIST = 2.2f
private const val HUE_SHIFT_SPEED = 0.12f
private const val AUTO_ROTATE_SPEED = 0.05f

private fun isLowRamDevice(context: Context): Boolean {
    val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
    return am?.isLowRamDevice == true
}

private fun hslToColor(h: Float, s: Float, l: Float, alpha: Float): Color {
    val c = (1f - kotlin.math.abs(2f * l - 1f)) * s
    val hp = (h * 6f) % 6f
    val x = c * (1f - kotlin.math.abs(hp % 2f - 1f))
    val (r1, g1, b1) = when {
        hp < 1f -> Triple(c, x, 0f)
        hp < 2f -> Triple(x, c, 0f)
        hp < 3f -> Triple(0f, c, x)
        hp < 4f -> Triple(0f, x, c)
        hp < 5f -> Triple(x, 0f, c)
        else -> Triple(c, 0f, x)
    }
    val m = l - c / 2f
    return Color(
        red = (r1 + m).coerceIn(0f, 1f),
        green = (g1 + m).coerceIn(0f, 1f),
        blue = (b1 + m).coerceIn(0f, 1f),
        alpha = alpha
    )
}

private class Particle(val seedIndex: Int, val count: Int) {
    var x = 0f
    var y = 0f
    var hue = 0f
    var sat = 0f
    var light = 0f
    var depth = 0f
}

@Composable
fun ParticleTorusBackground(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val particleCount = remember { if (isLowRamDevice(context)) 600 else 1600 }
    val particles = remember { List(particleCount) { i -> Particle(i, particleCount) } }
    var time by remember { mutableFloatStateOf(0f) }

    LaunchedEffect(Unit) {
        var lastNanos = 0L
        while (true) {
            withFrameNanos { frameNanos ->
                if (lastNanos != 0L) {
                    val deltaSeconds = (frameNanos - lastNanos) / 1_000_000_000f
                    time += deltaSeconds
                }
                lastNanos = frameNanos
            }
        }
    }

    Canvas(
        modifier = modifier
            .background(Color.Black)
            .graphicsLayer {
                if (Build.VERSION.SDK_INT >= 31) {
                    renderEffect = RenderEffect
                        .createBlurEffect(18f, 18f, Shader.TileMode.CLAMP)
                        .asComposeRenderEffect()
                }
            }
    ) {
        val w = size.width
        val h = size.height
        val cx = w / 2f
        val cy = h / 2f
        val pixelScale = min(w, h) / 140f
        val t = time * BREATH_SPEED
        val rotation = time * AUTO_ROTATE_SPEED

        for (p in particles) {
            val normalized = p.seedIndex / p.count.toFloat()

            val phi = acos(1.0 - 2.0 * normalized)
            val theta = Math.PI * 2.0 * p.seedIndex / GOLDEN_RATIO

            val phiWound = phi * COMPLEXITY + t * 0.4
            val thetaWound = theta + t * 0.25

            val x4 = cos(phiWound)
            val y4 = sin(phiWound)
            val z4 = cos(thetaWound)
            val w4 = sin(thetaWound)

            val angleXW = t * 0.7
            val cosXW = cos(angleXW)
            val sinXW = sin(angleXW)
            val x4Rot = x4 * cosXW - w4 * sinXW
            val w4Rot = x4 * sinXW + w4 * cosXW

            val angleYZ = t * 0.43
            val cosYZ = cos(angleYZ)
            val sinYZ = sin(angleYZ)
            val y4Rot = y4 * cosYZ - z4 * sinYZ

            val denom = w4Rot + PROJECTION_DIST
            val safeDenom = if (kotlin.math.abs(denom) < 0.001) 0.001 else denom
            val projectFactor = SCALE / safeDenom

            var finalX = (x4Rot * projectFactor).toFloat()
            var finalY = (y4Rot * projectFactor).toFloat()

            // Slow auto-rotation around the view axis, standing in for OrbitControls autoRotate
            val cosR = cos(rotation)
            val sinR = sin(rotation)
            val rotX = finalX * cosR - finalY * sinR
            val rotY = finalX * sinR + finalY * cosR
            finalX = rotX
            finalY = rotY

            val breathingAmplitude = 1.0 + 0.15 * sin(t * 1.5 + (finalX + finalY) * 0.02)

            val px = cx + (finalX * breathingAmplitude).toFloat() * pixelScale
            val py = cy + (finalY * breathingAmplitude).toFloat() * pixelScale

            val baseHue = normalized + w4Rot * 0.25 + time * HUE_SHIFT_SPEED
            val wrappedHue = (baseHue - kotlin.math.floor(baseHue)).toFloat()

            val saturation = (0.7 + 0.3 * sin(finalX * 0.05 + t)).toFloat().coerceIn(0f, 1f)
            val depthLightness = ((w4Rot + 1.0) * 0.5).toFloat()
            val lightness = (0.2f + 0.6f * depthLightness).coerceIn(0f, 1f)

            val color = hslToColor(wrappedHue, saturation, lightness, alpha = 0.85f)
            val radius = (1.2f + depthLightness * 1.8f) * pixelScale * 0.12f

            drawCircle(color = color, radius = radius, center = Offset(px, py))
        }
    }
}
