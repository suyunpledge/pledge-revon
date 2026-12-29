#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 surfaceSize;
    vec2 sceneSize;
    vec2 sceneOrigin;
    vec2 pointerPosition;
    vec4 tintColor;
    float cornerRadius;
    float shadowPadding;
    float refractionStrength;
    float frostAmount;
    float hoverAmount;
    float selectedAmount;
};
layout(binding = 1) uniform sampler2D backgroundTexture;
layout(binding = 2) uniform sampler2D blurredTexture;

float roundedBox(vec2 p, vec2 halfSize, float r) {
    vec2 q = abs(p) - halfSize + r;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

vec3 adjustVibrancy(vec3 c, float sat) {
    float luma = dot(c, vec3(0.2126, 0.7152, 0.0722));
    return clamp(mix(vec3(luma), c, sat), 0.0, 1.0);
}

void main() {
    vec2 fullSize = surfaceSize + vec2(shadowPadding * 2.0);
    vec2 local = qt_TexCoord0 * fullSize - shadowPadding;
    vec2 p = local - surfaceSize * 0.5;
    float minDim = min(surfaceSize.x, surfaceSize.y);
    float r = min(cornerRadius, minDim * 0.5);
    float d = roundedBox(p, surfaceSize * 0.5, r);
    float aa = max(fwidth(d), 0.65);
    float mask = 1.0 - smoothstep(-aa, aa, d);

    // Optical glass meniscus thickness: bends light around the bevel while keeping the center crisp.
    float thickness = clamp(minDim * 0.34, 8.0, 26.0);
    float rimDepth = clamp(1.0 + d / thickness, 0.0, 1.0);

    // SDF gradient defines the outward curved glass normal, including rounded corners.
    vec2 normal = normalize(vec2(
        roundedBox(p + vec2(0.5, 0.0), surfaceSize * 0.5, r) - roundedBox(p - vec2(0.5, 0.0), surfaceSize * 0.5, r),
        roundedBox(p + vec2(0.0, 0.5), surfaceSize * 0.5, r) - roundedBox(p - vec2(0.0, 0.5), surfaceSize * 0.5, r)
    ) + vec2(0.00001));

    // Convex Liquid Glass lens profile + subtle prismatic dispersion on the curved rim.
    float lens = pow(rimDepth, 2.15) * (1.0 - rimDepth * 0.42);
    vec2 displaced = sceneOrigin + local - normal * (refractionStrength * 1.18) * lens;
    vec2 uv = clamp(displaced / sceneSize, vec2(0.001), vec2(0.999));
    vec2 dispersion = normal * lens * (1.35 + hoverAmount * 0.45) / sceneSize;

    vec3 clear = vec3(
        texture(backgroundTexture, clamp(uv + dispersion, vec2(0.001), vec2(0.999))).r,
        texture(backgroundTexture, uv).g,
        texture(backgroundTexture, clamp(uv - dispersion, vec2(0.001), vec2(0.999))).b
    );
    vec3 frosted = texture(blurredTexture, uv).rgb;

    // Rim is optically clearer than the frosted core, mimicking real curved Liquid Glass.
    float localFrost = clamp(frostAmount * (1.0 - pow(rimDepth, 2.4) * 0.52), 0.12, 0.96);
    vec3 col = mix(clear, frosted, localFrost);

    // Apple-style optical vibrancy so aurora colors glow through instead of turning muddy grey.
    col = adjustVibrancy(col, 1.28 + selectedAmount * 0.14);

    // Tinted glass absorption layer.
    float tintAlpha = clamp(tintColor.a + selectedAmount * 0.06, 0.0, 0.94);
    col = mix(col, tintColor.rgb, tintAlpha);

    // Subtle internal glass body lift + overhead studio softbox sheen.
    col += vec3(0.018, 0.024, 0.034) + selectedAmount * vec3(0.024, 0.040, 0.062);
    float topSheen = pow(1.0 - clamp(local.y / max(surfaceSize.y, 1.0), 0.0, 1.0), 3.4);
    col += topSheen * vec3(0.044, 0.052, 0.064);

    // Dual-lobe Fresnel specular bevel: crisp top-left overhead key + warm/caustic bottom-right bounce.
    float keyLight = pow(max(dot(normal, normalize(vec2(-0.52, -0.85))), 0.0), 2.2);
    float bounceLight = pow(max(dot(normal, normalize(vec2(0.58, 0.81))), 0.0), 2.8);
    float topEdge = pow(max(-normal.y, 0.0), 3.0);

    // Razor-crisp specular bevel hairline + broader translucent Fresnel rim glow.
    float hairline = exp(-pow((d + 0.75) / 0.62, 2.0));
    float innerMeniscus = exp(-pow((d + 2.4) / 2.2, 2.0));
    vec3 keyColor = vec3(0.92, 0.96, 1.0);
    vec3 bounceColor = mix(vec3(0.68, 0.84, 1.0), clamp(frosted * 2.4 + vec3(0.22), 0.0, 1.0), 0.48);

    col += hairline * (
        vec3(0.068, 0.078, 0.095)
        + keyColor * (0.38 * keyLight + 0.14 * topEdge)
        + bounceColor * (0.16 * bounceLight)
        + vec3(0.07, 0.11, 0.16) * selectedAmount
    );
    col += innerMeniscus * (
        keyColor * (0.075 * keyLight)
        + bounceColor * (0.048 * bounceLight)
    );
    col += pow(rimDepth, 3.8) * (keyColor * 0.055 * keyLight + bounceColor * 0.036 * bounceLight);

    // Interactive cursor specular illumination (soft surface bloom + heightened rim glint).
    float ptrDist = length((local - pointerPosition) / vec2(150.0, 110.0));
    float pointerGlow = exp(-ptrDist * 2.35);
    float pointerRim = exp(-length(local - pointerPosition) / 76.0) * hairline;
    col += hoverAmount * (pointerGlow * vec3(0.048, 0.058, 0.074) + pointerRim * vec3(0.24, 0.28, 0.34));

    // Two-tier floating elevation shadow (tight contact + soft ambient diffusion).
    float shadowD = roundedBox(p - vec2(0.0, 3.5), surfaceSize * 0.5, r);
    float shadowTight = exp(-max(shadowD, 0.0) / 3.2) * 0.24;
    float shadowSoft = exp(-max(shadowD - 0.5, 0.0) / 9.0) * 0.22;
    float shadow = (shadowTight + shadowSoft) * (1.0 - mask);

    fragColor = vec4(col * mask, clamp(mask + shadow, 0.0, 1.0)) * qt_Opacity;
}
