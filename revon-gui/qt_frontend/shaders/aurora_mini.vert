#version 440
layout(location = 0) in vec4 qt_Vertex;
layout(location = 1) in vec2 qt_MultiTexCoord0;
layout(location = 0) out vec2 uv;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 region;
    vec4 rig;
    vec4 joint;
    vec4 dyn;
    vec4 contact;
};

vec2 rotateAround(vec2 p,vec2 pivot,float a) {
    float c=cos(a), s=sin(a);
    return pivot + mat2(c,s,-s,c)*(p-pivot);
}
void main() {
    vec2 st=qt_MultiTexCoord0;
    uv=region.xy+st*region.zw;
    // rig.xy are the dimensions in standing heights; zw are the pivot.
    // The feet are fixed to the contact line. A neck, two ear joints, a
    // pelvis and two linked tail segments share a single continuous mesh.
    vec2 p=st*rig.xy-rig.zw;
    vec2 original=p;
    // RGBA sheets add 1 to the normalised standing height. This keeps
    // short landing poses hinged at the same anatomical landmarks.
    float k=dyn.z>1.5 ? dyn.z-1. : dyn.z;
    float high=-p.y/max(k,0.5);
    float torso=smoothstep(.09,.38,high);
    float head=smoothstep(.39,.60,high);
    float ears=smoothstep(.72,.95,high)*smoothstep(.025,.135,abs(p.x));
    float tail=smoothstep(.07,.24,p.x*dyn.y)*(1.-smoothstep(.29,.58,high));
    float tip=tail*smoothstep(.18,.34,p.x*dyn.y);
    // Distal first, then parent transforms. The face moves rigidly with the skull.
    vec2 root=vec2(.067*dyn.y,-.24*k);
    p=mix(p,rotateAround(p,root+vec2(.14*dyn.y,-.015),dyn.x),tip);
    p=mix(p,rotateAround(p,root,joint.w),tail);
    float side=original.x<0.?-1.:1.;
    p=mix(p,rotateAround(p,vec2(.126*side,-.76*k),joint.z*side),ears);
    p=mix(p,rotateAround(p,vec2(0.,-.46*k),joint.y),head);
    p=mix(p,rotateAround(p,vec2(0.,-.24*k),joint.x),torso);
    // Hold just the support boot in world space. Let the stride bounce
    // travel up through the knee, leaving the raised foot free to swing.
    float boot=(1.-smoothstep(.065,.24,high))*
               (1.-smoothstep(.091,.265,abs(original.x-contact.x)));
    p.x+=contact.y*boot;
    // Absorb the landing through the knees. The face above the collar
    // travels as a rigid group, and the toes stay on the floor.
    p.y+=contact.z*smoothstep(.07,.56,high);
    // In the New Year drawings the tail crosses behind the hips on a
    // kick, and streams above the ears in freefall. Shorten the projected
    // plume at each turn. Leave the face, hands and planted boot alone.
    // All other rigs pass zero in contact.w.
    if (contact.w>0.) {
        float lift=max(0.,-original.y-.82);
        float fan=smoothstep(.64,.98,-original.y);
        p.y+=lift*.54*contact.w;
        p.x-=fan*contact.w*(original.x+.02)*.27;
    } else if (contact.w<0.) {
        // The right-side drawing contains the foreshortened boot.
        float trailing=max(0.,original.x*dyn.y-(dyn.y>0. ? .274 : .169));
        p.x+=dyn.y*trailing*contact.w*.56*(1.-smoothstep(.33,.64,high));
    }
    vec2 local=qt_Vertex.xy+(p-original)*dyn.w;
    gl_Position=qt_Matrix*vec4(local,qt_Vertex.zw);
}
