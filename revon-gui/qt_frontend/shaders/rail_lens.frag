#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 lensSize;
    vec2 railSize;
    vec2 railCenter;
    float strength;
};
layout(binding = 1) uniform sampler2D railTexture;

void main() {
    vec2 p = (qt_TexCoord0 - 0.5) * lensSize;
    float radius = min(lensSize.x, lensSize.y) * 0.5;
    vec2 q = p - vec2(clamp(p.x, -lensSize.x * 0.5 + radius, lensSize.x * 0.5 - radius), 0);
    float depth = clamp(1.0 - length(q) / max(radius, 1.0), 0.0, 1.0);
    float coverage = smoothstep(0.6, 2.0, radius - length(q));
    // A thicker centre magnifies the rail and its stops. Leave the shell's rim clear.
    vec2 samplePoint = railCenter + p / (1.0 + (0.32 + 0.68 * strength) * depth);
    vec2 uv = samplePoint / max(railSize, vec2(1.0));
    vec2 inside = min(samplePoint, railSize - samplePoint);
    float edge = smoothstep(-0.5, 0.5, min(inside.x, inside.y));
    fragColor = texture(railTexture, clamp(uv, 0.0, 1.0)) * (edge * coverage * 0.74 * qt_Opacity);
}
