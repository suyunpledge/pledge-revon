#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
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
layout(binding = 1) uniform sampler2D atlas;

void main() {
    vec2 uv = region.xy + qt_TexCoord0 * region.zw;
    vec4 sampleColor = texture(atlas, uv);
    // The working sheets have two different paper colours. Compute coverage
    // at the original texel scale: pale trim and white hair must stay opaque.
    if (paper > .5) {
        vec3 bg = (paper < 1.5 ? vec3(228.,238.,254.) : vec3(225.,237.,254.)) / 255.;
        vec3 delta = abs(sampleColor.rgb - bg);
        float d = max(max(delta.r, delta.g), delta.b);
        // The paper is blue. Whites of the coat are much closer to
        // neutral, even where the luminance is identical.
        float chroma = abs((sampleColor.g - sampleColor.r)-(bg.g - bg.r));
        float a = smoothstep(6./255., 13./255., max(d,1.65*chroma));
        if (paper > 1.5) {
            vec2 p = uv * vec2(1536.,1024.);
            float line = clamp(394. - max(0., p.y-820.)*.58, 349., 394.);
            if ((pose == 4. && p.x > line) || (pose == 5. && p.x < line)) a=0.;
            if (pose == 5. && (p.y < 830. && p.x > 710.)) a=0.;
            // Leave printed contact shadows on the reference board.
            bool ground = (p.y<515. && p.y>490.) || p.y>953.;
            if (pose == 5. && p.x>693. && p.y>927.) {
                float halo=1.-smoothstep(6.,20.,length(p-vec2(716.,960.)));
                a *= max(halo,1.-smoothstep(947.,953.,p.y));
            }
            if (pose == 4. && p.x>203. && p.y>945.) a=0.;
            if (pose == 0. && (p.x < 193. && p.y>495.)) a=0.;
            if (ground && sampleColor.g>sampleColor.r && !(pose == 5. && p.x>675.))
                a *= smoothstep(.10, .26, d);
        }
        fragColor = vec4(clamp(sampleColor.rgb-(1.-a)*bg, vec3(0), vec3(a)), a)*qt_Opacity;
    } else {
        // The transparent sheets include low-alpha studio bloom outside
        // their silhouettes. Don't turn it into a rectangular mouse target.
        float a = smoothstep(.235, .89, sampleColor.a);
        fragColor = vec4(min(sampleColor.rgb/max(sampleColor.a,.001),vec3(1.))*a,a)*qt_Opacity;
    }
}
