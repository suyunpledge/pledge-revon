#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 curl;
};
layout(binding = 1) uniform sampler2D source;
void main() {
    vec4 color=texture(source,qt_TexCoord0);
    float a=smoothstep(.235,.89,color.a);
    fragColor=vec4(min(color.rgb/max(.001,color.a),vec3(1.))*a,a)*qt_Opacity;
}
