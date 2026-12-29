#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 direction;
};
layout(binding = 1) uniform sampler2D sourceTexture;

// 9-tap separable Gaussian blur for silky Apple-style frosted glass diffusion.
void main() {
    vec2 uv = qt_TexCoord0;
    vec4 c = texture(sourceTexture, uv) * 0.1630;
    c += texture(sourceTexture, clamp(uv + direction * 1.40, 0.0, 1.0)) * 0.2480;
    c += texture(sourceTexture, clamp(uv - direction * 1.40, 0.0, 1.0)) * 0.2480;
    c += texture(sourceTexture, clamp(uv + direction * 3.30, 0.0, 1.0)) * 0.1280;
    c += texture(sourceTexture, clamp(uv - direction * 3.30, 0.0, 1.0)) * 0.1280;
    c += texture(sourceTexture, clamp(uv + direction * 5.20, 0.0, 1.0)) * 0.0425;
    c += texture(sourceTexture, clamp(uv - direction * 5.20, 0.0, 1.0)) * 0.0425;
    fragColor = c * qt_Opacity;
}
