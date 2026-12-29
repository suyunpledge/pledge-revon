#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
};
layout(binding = 1) uniform sampler2D source;
void main() {
    vec4 color = texture(source,qt_TexCoord0);
    // Keep transparent margins click-through even where two faint regions overlap.
    float coverage = smoothstep(.055,.31,color.a);
    fragColor = color * (coverage*qt_Opacity);
}
