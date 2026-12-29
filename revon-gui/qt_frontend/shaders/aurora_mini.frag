#version 440
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 region;
    vec4 rig;
    vec4 joint;
    vec4 dyn;
    vec4 contact;
};
layout(binding = 1) uniform sampler2D atlas;
void main() {
    vec4 ink=texture(atlas,uv);
    if (dyn.z>1.5) {
        // The reaction atlas is already RGBA. Suppress barely visible matte
        // leakage so the window remains click-through around the silhouette.
        float a=smoothstep(.11,.89,ink.a);
        fragColor=vec4(min(ink.rgb/max(ink.a,.001),vec3(1.))*a,a)*qt_Opacity;
    } else {
        vec3 bg=vec3(37.,51.,84.)/255.;
        vec3 d=abs(ink.rgb-bg);
        float cover=smoothstep(.011,.057,max(d.r,max(d.g,d.b)));
        fragColor=vec4(clamp(ink.rgb-(1.-cover)*bg,vec3(0.),vec3(cover)),cover)*qt_Opacity;
    }
}
