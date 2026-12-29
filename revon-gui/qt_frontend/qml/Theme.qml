pragma Singleton
import QtQuick

QtObject {
    // Canvas & depth
    readonly property color bgBase: "#0b0f17"
    readonly property color bgFallback: "#111722"
    readonly property color sidebarBg: "#780a0f18"
    readonly property color divider: "#1effffff"

    // Typography hierarchy
    readonly property color textPrimary: "#f2f6fb"
    readonly property color textSecondary: "#b6c4d4"
    // Muted/caption text must stay >= 4.5:1 on the lightest glass over the aurora
    // band (~#24384a); dim is for decorative/disabled text only (>= 3:1).
    readonly property color textMuted: "#96a6b8"
    readonly property color textDim: "#7c8ca0"
    readonly property color textBody: "#e4ebf4"
    readonly property int captionSize: 12
    readonly property int labelSize: 13
    readonly property int itemSize: 14
    readonly property int titleSize: 17
    readonly property int displaySize: 28
    readonly property color iconInk: "#c4d4e8"
    readonly property color activeIcon: "#98ceff"

    // Brand & interactive accents (Sapphire Steel + revon Ember)
    readonly property color accent: "#5ea2ff"
    readonly property color accentInk: "#f4f8ff"
    readonly property color accentTint: "#882a5998"
    readonly property color selectedTint: "#7a2e4d72"
    readonly property color glassTint: "#24243246"
    readonly property color ember: "#eba460"

    // Primary action: the single most salient control on a surface (send, approve).
    readonly property color primaryFill: "#3a7ee2"
    readonly property color primaryFillHover: "#4c8ff2"
    readonly property color primaryBorder: "#99c4ff"

    // Aurora brand (the fox mark's teal → indigo). Reserved for the one or two hero
    // actions per screen (new chat, send) and selection indicators, so it stays rare.
    // Deep stops keep white text >= 6.5:1 across the whole gradient.
    readonly property color brandStart: "#0f7674"
    readonly property color brandEnd: "#4f58c8"
    readonly property color brandStartHover: "#148785"
    readonly property color brandEndHover: "#5e68db"
    readonly property color brandBorder: "#78d2f4ee"
    readonly property color brandGlow: "#364fd8c4"
    readonly property color auroraTeal: "#4fd8c4"
    readonly property color auroraViolet: "#a58bff"

    // Depth: section labels and the rail that marks the selected row in a list.
    readonly property color sectionLabel: "#7f8ea2"
    readonly property color indicator: "#4fd8c4"
    readonly property color railTint: "#1cffffff"

    // Keyboard focus ring: visible on every surface, never used for anything else.
    readonly property color focusRing: "#a9cbff"
    readonly property int focusRingWidth: 2

    // Opaque card over content (approval, confirmations): content must not bleed through.
    readonly property color overlayCard: "#fb141b25"
    readonly property color scrim: "#a0060910"

    // User message bubble
    readonly property color userBubble: "#30334a66"
    readonly property color userBubbleBorder: "#2effffff"

    // Semantic status colors
    readonly property color success: "#6fd69e"
    readonly property color successText: "#cdebd9"
    readonly property color warning: "#eab875"
    readonly property color warningText: "#f3d8ad"
    readonly property color warningBorder: "#8ceab875"
    readonly property color danger: "#f08a8a"
    readonly property color dangerSurface: "#dc2c181b"
    readonly property color dangerBorder: "#55e06c6c"
    readonly property color dangerText: "#f6c7c4"
    readonly property color dangerTint: "#6852262a"

    // Solid-mode fallback surfaces
    readonly property color solidSurface: "#222a36"
    readonly property color solidSelected: "#2d3b4e"
    readonly property color solidPrimary: "#244775"
    readonly property color solidBorder: "#5c697a"
}
