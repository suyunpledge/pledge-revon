#version 440
layout(location = 0) in vec4 qt_Vertex;
layout(location = 1) in vec2 qt_MultiTexCoord0;
layout(location = 0) out vec2 qt_TexCoord0;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 curl;
};
vec2 hinge(vec2 p,vec2 anchor,float angle) {
    float c=cos(angle), s=sin(angle);
    return anchor + mat2(c,s,-s,c)*(p-anchor);
}
void main() {
    qt_TexCoord0=qt_MultiTexCoord0;
    vec2 p=qt_Vertex.xy;
    float h=qt_MultiTexCoord0.y;
    // Local pivots in logical coordinates. The free tuft follows the mid-joint.
    p=hinge(p,vec2(31.,73.),curl.y*smoothstep(.66,.92,h));
    p=hinge(p,vec2(30.,46.),curl.x*smoothstep(.32,.65,h));
    gl_Position=qt_Matrix*vec4(p,qt_Vertex.zw);
}
