#version 440
layout(location=0) in vec4 qt_Vertex;
layout(location=1) in vec2 qt_MultiTexCoord0;
layout(location=0) out vec2 uv;
layout(std140,binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 region;
    vec4 joints;
    vec4 effects;
};

void main() {
    vec2 t=qt_MultiTexCoord0;
    uv=region.xy+t*region.zw;
    float h=1.-t.y;
    // A planted shoe stays on the floor through a breath or a bow.
    float torso=smoothstep(.18,.76,h);
    float neck=smoothstep(.68,.83,h);
    float arm=1.-smoothstep(.20,.32,t.x);
    vec2 p=qt_Vertex.xy;
    p.y+=joints.x*torso;
    p.x+=joints.y*neck;
    float brush=smoothstep(.04,.17,h)*(1.-smoothstep(.46,.62,h))*arm;
    p.x+=joints.z*brush;
    p.y+=joints.w*brush;
    gl_Position=qt_Matrix*vec4(p,qt_Vertex.zw);
}
