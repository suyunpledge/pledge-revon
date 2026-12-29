# DESIGN.md — Revon Desktop (Polar Aurora Liquid Glass)

## 1. Visual Direction & Mood
- **Archetype**: Apple Liquid Glass over Polar Aurora Night Sky (macOS Tahoe / visionOS tactile optical craft).
- **Density**: Comfortable desktop workbench — spacious reading column (`<= 800px`), tactile floating chrome, quiet secondary controls.
- **Anti-goals**: No generic neon-purple SaaS glows, no flat dull grey boxes over dark backgrounds, no competing double borders, no magic spacing numbers.

## 2. Color Tokens (Dark Polar Aurora)
- `--bg-canvas`: `#0b0f17` (deep polar zenith)
- `--bg-fallback`: `#111722`
- `--bg-sidebar`: translucent frosted glass over `#0a0f18` with specular hairline divider
- `--glass-tint`: `#24243246` (cool optical crystal base, paired with 1.28× vibrancy)
- `--glass-selected`: `#7a2e4d72` (luminous sapphire-ice selection)
- `--text-primary`: `#f2f6fb` (`>= 13:1` on canvas)
- `--text-body`: `#e4ebf4` (`>= 11:1` on canvas)
- `--text-secondary`: `#b6c4d4` (`>= 7.5:1`)
- `--text-muted`: `#96a6b8` (`>= 5.0:1` on lightest aurora glass)
- `--text-dim`: `#7c8ca0` (decorative/disabled only, `>= 3.2:1`)
- `--accent-primary`: `#5ea2ff` (Sapphire Steel)
- `--brand-gradient`: `#0f7674` → `#4f58c8` (refined deep aurora glass, white ink `>= 6.5:1`)
- `--ember`: `#eba460` (contemplation / warm highlight)
- `--status-success / warning / danger`: `#6fd69e` / `#eab875` / `#f08a8a`
- `--focus-ring`: `#a9cbff` (`2px` outer ring, WCAG 2.4.7)

## 3. Typography
- **Display**: `28px`, SemiBold (`600`), tight tracking (`-0.02em`)
- **Title / Section**: `17–20px`, SemiBold (`600`)
- **Body / Chat**: `15px`, Regular (`400`), line-height `1.55`, max reading column `800px`
- **Label / Controls**: `13–14px`, Regular/Medium (`400–500`)
- **Caption / Meta**: `12px`, Regular/Medium (`400–500`), never below `12px` for readable labels

## 4. Spacing, Grid & Concentric Radii
- **Scale**: Strict 4px / 8px rhythm (`4, 8, 12, 16, 20, 24, 32px`; `2px / 6px / 10px` optical nudges only).
- **Law of Proximity**: `inner element gap <= container padding < sibling section gap`.
- **Concentric Radii**:
  - Floating composer / modals: outer `24px`, inner padding `16px`, inner pills `12px`.
  - Sidebar cards / popups: outer `16–20px`, controls `12px`, pills `height / 2`.
- **Hit Targets**: `>= 36px` desktop toolbar buttons, `40px` primary send/stop orb, `48px` list rows.

## 5. Liquid Glass Optics & Motion
- **Refraction**: SDF curved meniscus (`thickness = clamp(min(w,h) * 0.34, 8, 26)`), prismatic RGB dispersion at the curved rim only, razor-sharp center for text legibility.
- **Vibrancy & Fresnel**: `1.28×` optical saturation on refracted backdrop, dual-lobe overhead + caustic bottom-right Fresnel specular rim, interactive cursor rim glint, two-tier ambient + contact shadow.
- **Motion**: Decelerating cubic curves (`140–220ms`), compositor-only animations, full `reduceMotion` and `solid` (reduced transparency) fallbacks.
