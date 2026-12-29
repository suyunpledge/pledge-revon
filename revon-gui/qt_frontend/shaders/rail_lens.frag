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
    vec2 q = p - vec2(clamp(p.x, -lensSize.x * 0.5 + radius, lensSize.x * 0.5 - radius), 0.0);
    float dist = length(q);
    float depth = clamp(1.0 - dist / max(radius, 1.0), 0.0, 1.0);
    float coverage = smoothstep(0.6, 2.0, radius - dist);

    // Convex Liquid Glass magnifier with subtle chromatic dispersion at the lens rim.
    vec2 samplePoint = railCenter + p / (1.0 + (0.36 + 0.72 * strength) * depth);
    vec2 uv = samplePoint / max(railSize, vec2(1.0));
    vec2 disp = (q / max(dist, 0.001)) * (1.0 - depth) * 0.9 / max(railSize, vec2(1.0));
    vec4 refracted = vec4(
        texture(railTexture, clamp(uv + disp, 0.0, 1.0)).r,
        texture(railTexture, clamp(uv, 0.0, 1.0)).g,
        texture(railTexture, clamp(uv - disp, 0.0, 1.0)).b,
        texture(railTexture, clamp(uv, 0.0, 1.0)).a
    );
    vec2 inside = min(samplePoint, railSize - samplePoint);
    float edge = smoothstep(-0.5, 0.5, min(inside.x, inside.y));
    float specular = pow(clamp(1.0 - (p.y + radius) / max(radius * 2.0, 1.0), 0.0, 1.0), 3.0) * 0.16;
    fragColor = (refracted * (edge * 0.78) + vec4(vec3(specular), specular)) * (coverage * qt_Opacity);
}
