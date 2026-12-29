#version 440
layout(location=0) in vec2 uv;
layout(location=0) out vec4 fragColor;
layout(std140,binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 region;
    vec4 joints;
    vec4 effects;
};
layout(binding=1) uniform sampler2D atlasTexture;

void main() {
    vec4 ink=texture(atlasTexture,uv);
    vec3 rgb=min(ink.rgb/max(ink.a,.001),vec3(1.));
    float coverage=smoothstep(.23,.88,ink.a);
    if (effects.x==3.) coverage=smoothstep(.57,.94,ink.a);
    fragColor=vec4(rgb*coverage,coverage)*qt_Opacity;
}
