#version 440
layout(location=0) in vec4 qt_Vertex;
layout(location=1) in vec2 qt_MultiTexCoord0;
layout(location=0) out vec2 qt_TexCoord0;
layout(std140,binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 region;
    float paper;
    float pose;
    vec4 anatomy;
    vec4 joints;
    vec4 follow;
    vec4 dynamics;
};
vec2 rotateAt(vec2 p, vec2 origin, float angle) {
    float c=cos(angle), s=sin(angle);
    return origin + mat2(c,s,-s,c)*(p-origin);
}
void main(){
    qt_TexCoord0=qt_MultiTexCoord0;
    vec2 p=qt_MultiTexCoord0*anatomy.xy-anatomy.zw;
    vec2 rest=p;
    float h=-p.y, side=follow.y;
    float reach=p.x*side;
    float tail=smoothstep(.088,.218,reach)*smoothstep(.10,.21,h)*(1.-smoothstep(.37,.51,h));
    float torso=smoothstep(.16,.56,h);
    float head=smoothstep(.68,.80,h);
    float ear=smoothstep(.878,.986,h)*smoothstep(.011,.076,abs(p.x));
    float sleeve=smoothstep(.115,.225,abs(p.x))*smoothstep(.36,.48,h)*(1.-smoothstep(.60,.74,h));
    // The tip follows the tail base with a delay. Anchor boots and preserve
    // the face as a rigid region between the neck and the ears.
    vec2 tip=rotateAt(p,vec2(.19*side,-.283),follow.z);
    p=mix(p,tip,tail*smoothstep(.15,.255,reach));
    p=mix(p,rotateAt(p,vec2(.075*side,-.465),joints.w),tail);
    p=mix(p,rotateAt(p,vec2(.068*sign(rest.x),-.89),joints.z*sign(rest.x)),ear);
    p=mix(p,rotateAt(p,vec2(0.,-.733),joints.y),head);
    p=mix(p,rotateAt(p,vec2(.071*sign(rest.x),-.687),follow.w*sign(rest.x)),sleeve);
    p=mix(p,rotateAt(p,vec2(0.,-.414),joints.x),torso);
    p.y+=follow.x*torso;
    // Seated knee, hanging from the seat plane. Keep the hand on the ledge.
    float calf=(1.-smoothstep(.21,.39,h))*(1.-smoothstep(-.085,-.01,rest.x));
    p=mix(p,rotateAt(p,vec2(-.051,-.38),dynamics.x),calf);
    // While carried, the hands stay at their grip and the lower body trails.
    p=mix(p,rotateAt(p,vec2(.04,-.80),dynamics.y),1.-smoothstep(.58,.83,h));
    // Project the turn between the eight drawn views. The head leads,
    // the tail passes behind; both soles rotate about their contact points.
    float toe=1.-smoothstep(.10,.19,h);
    p.x+=dynamics.w*(.034*head+.025*toe-.154*tail)
           -dynamics.z*rest.x*(.15*head+.42*sleeve+.36*toe);
    gl_Position=qt_Matrix*vec4(qt_Vertex.xy+(p-rest)*226.,qt_Vertex.zw);
}
