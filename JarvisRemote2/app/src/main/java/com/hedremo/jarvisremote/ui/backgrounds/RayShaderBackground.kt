package com.hedremo.jarvisremote.ui.backgrounds

import android.graphics.RuntimeShader
import android.os.Build
import androidx.annotation.RequiresApi
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ShaderBrush
import androidx.compose.ui.graphics.graphicsLayer
import com.hedremo.jarvisremote.ui.theme.JarvisBgDark
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.JarvisYellow

enum class RayOrigin { TOP_RIGHT, TOP_LEFT, BOTTOM_RIGHT, BOTTOM_LEFT }

/** Port of rays.jsx's SideRays WebGL shader — corner light rays behind screen content. */
private const val RAY_SHADER_SRC = """
uniform float2 iResolution;
uniform float iTime;
uniform float iSpeed;
uniform float3 iRayColor1;
uniform float3 iRayColor2;
uniform float iIntensity;
uniform float iSpread;
uniform float iFlipX;
uniform float iFlipY;
uniform float iTilt;
uniform float iSaturation;
uniform float iBlend;
uniform float iFalloff;
uniform float iOpacity;

float rayStrength(float2 raySource, float2 rayRefDirection, float2 coord, float seedA, float seedB, float speed) {
  float2 sourceToCoord = coord - raySource;
  float cosAngle = dot(normalize(sourceToCoord), rayRefDirection);
  return clamp(
    (0.45 + 0.15 * sin(cosAngle * seedA + iTime * speed)) +
    (0.3 + 0.2 * cos(-cosAngle * seedB + iTime * speed)),
    0.0, 1.0) *
    clamp((iResolution.x - length(sourceToCoord)) / iResolution.x, 0.5, 1.0);
}

half4 main(float2 fragCoord) {
  float2 coord = fragCoord;
  if (iFlipX > 0.5) coord.x = iResolution.x - coord.x;
  if (iFlipY > 0.5) coord.y = iResolution.y - coord.y;

  float2 rayPos = float2(iResolution.x * 1.1, -0.5 * iResolution.y);

  float tiltRad = iTilt * 3.14159265 / 180.0;
  float cs = cos(tiltRad);
  float sn = sin(tiltRad);
  float2 rel = coord - rayPos;
  float2 tiltedCoord = float2(rel.x * cs - rel.y * sn, rel.x * sn + rel.y * cs) + rayPos;

  float halfSpread = iSpread * 0.275;
  float2 rayRefDir1 = normalize(float2(cos(0.785398 + halfSpread), sin(0.785398 + halfSpread)));
  float2 rayRefDir2 = normalize(float2(cos(0.785398 - halfSpread), sin(0.785398 - halfSpread)));

  float4 rays1 = float4(iRayColor1, 1.0) * rayStrength(rayPos, rayRefDir1, tiltedCoord, 36.2214, 21.11349, iSpeed);
  float4 rays2 = float4(iRayColor2, 1.0) * rayStrength(rayPos, rayRefDir2, tiltedCoord, 22.3991, 18.0234, iSpeed * 0.2);

  float4 color = rays1 * (1.0 - iBlend) * 0.9 + rays2 * iBlend * 0.9;

  float distanceToLight = length(fragCoord - float2(rayPos.x, iResolution.y - rayPos.y)) / iResolution.y;
  float brightness = iIntensity * 0.4 / pow(max(distanceToLight, 0.001), iFalloff);
  color.rgb *= brightness;

  float gray = dot(color.rgb, float3(0.299, 0.587, 0.114));
  color.rgb = mix(float3(gray), color.rgb, iSaturation);

  color.a = max(color.r, max(color.g, color.b)) * iOpacity;
  return half4(color);
}
"""

private fun originFlip(origin: RayOrigin): Pair<Float, Float> = when (origin) {
    RayOrigin.TOP_RIGHT -> 0f to 0f
    RayOrigin.TOP_LEFT -> 1f to 0f
    RayOrigin.BOTTOM_RIGHT -> 0f to 1f
    RayOrigin.BOTTOM_LEFT -> 1f to 1f
}

@Composable
fun RayShaderBackground(
    modifier: Modifier = Modifier,
    rayColor1: Color = JarvisYellow,
    rayColor2: Color = JarvisCyan,
    origin: RayOrigin = RayOrigin.TOP_RIGHT,
    intensity: Float = 1.6f,
    spread: Float = 2f,
    tilt: Float = 0f,
    saturation: Float = 1.3f,
    blend: Float = 0.75f,
    falloff: Float = 1.6f,
    opacity: Float = 0.55f,
) {
    if (Build.VERSION.SDK_INT >= 33) {
        RayShaderBackgroundAgsl(
            modifier, rayColor1, rayColor2, origin, intensity, spread, tilt, saturation, blend, falloff, opacity
        )
    } else {
        RayShaderBackgroundFallback(modifier, rayColor1, rayColor2, origin, opacity)
    }
}

@Composable
@RequiresApi(Build.VERSION_CODES.TIRAMISU)
private fun RayShaderBackgroundAgsl(
    modifier: Modifier,
    rayColor1: Color,
    rayColor2: Color,
    origin: RayOrigin,
    intensity: Float,
    spread: Float,
    tilt: Float,
    saturation: Float,
    blend: Float,
    falloff: Float,
    opacity: Float,
) {
    val shader = remember { RuntimeShader(RAY_SHADER_SRC) }
    val brush = remember(shader) { ShaderBrush(shader) }

    val (flipX, flipY) = originFlip(origin)

    Canvas(
        modifier = modifier.graphicsLayer().background(JarvisBgDark)
    ) {
        val w = size.width
        val h = size.height
        if (w <= 0f || h <= 0f) return@Canvas

        shader.setFloatUniform("iResolution", w, h)
        shader.setFloatUniform("iTime", 0.65f)
        shader.setFloatUniform("iSpeed", 2.5f)
        shader.setFloatUniform("iRayColor1", rayColor1.red, rayColor1.green, rayColor1.blue)
        shader.setFloatUniform("iRayColor2", rayColor2.red, rayColor2.green, rayColor2.blue)
        shader.setFloatUniform("iIntensity", intensity)
        shader.setFloatUniform("iSpread", spread)
        shader.setFloatUniform("iFlipX", flipX)
        shader.setFloatUniform("iFlipY", flipY)
        shader.setFloatUniform("iTilt", tilt)
        shader.setFloatUniform("iSaturation", saturation)
        shader.setFloatUniform("iBlend", blend)
        shader.setFloatUniform("iFalloff", falloff)
        shader.setFloatUniform("iOpacity", opacity)

        drawRect(brush = brush)
    }
}

@Composable
private fun RayShaderBackgroundFallback(
    modifier: Modifier,
    rayColor1: Color,
    rayColor2: Color,
    origin: RayOrigin,
    opacity: Float,
) {
    val (flipX, flipY) = originFlip(origin)
    Canvas(modifier = modifier.graphicsLayer().background(JarvisBgDark)) {
        val w = size.width
        val h = size.height
        val cornerX = if (flipX > 0.5f) 0f else w
        val cornerY = if (flipY > 0.5f) h else 0f
        drawRect(
            brush = Brush.radialGradient(
                colors = listOf(
                    rayColor1.copy(alpha = opacity * 0.5f),
                    rayColor2.copy(alpha = opacity * 0.25f),
                    Color.Transparent
                ),
                center = Offset(cornerX, cornerY),
                radius = maxOf(w, h) * 0.9f
            )
        )
    }
}
