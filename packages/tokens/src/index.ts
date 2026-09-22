/**
 * Tok-Tok design tokens.
 *
 * The single source of visual truth. Web consumes these as CSS custom
 * properties (`tokens.css`, generated from this file); React Native consumes
 * the same objects directly. That is the whole reason tokens live in their
 * own package rather than inside the Tailwind config — a StyleSheet cannot
 * read a CSS variable.
 *
 * "Directly" is load-bearing, and `package.json` spells it out with a
 * `react-native` condition pointing here rather than at `dist`. Metro is
 * handed this file and transpiles it like any other module; the compiled
 * `dist` is for web and Node only. Pointing Metro at `dist` compiles fine on
 * a machine that has run `turbo build` and fails on any that has not —
 * including every EAS builder, which only ever runs `npm install`. This file
 * therefore imports nothing: it has to stand alone as a Metro entry point.
 *
 * Palette: ink-teal ground with a saffron-amber accent. Cool neutrals carry
 * a deliberate teal bias so they read as chosen rather than inherited, and
 * the accent is the only warm thing on the screen — which is what makes the
 * recording state impossible to miss.
 */

export const color = {
  light: {
    ground: '#EFF3F3',
    surface: '#FFFFFF',
    surfaceRaised: '#E6EDEC',
    ink: '#0D1B1E',
    inkMid: '#35494C',
    inkSoft: '#5E7275',
    rule: '#CFDAD9',
    ruleSoft: '#DEE7E6',
    accent: '#B0570C',
    accentInk: '#7A3C07',
    accentWash: '#F6E7D6',
    /** Own-message bubble. Deliberately not the accent: the accent belongs to voice. */
    bubbleSelf: '#DCE9E7',
    bubbleOther: '#FFFFFF',
    danger: '#9E3018',
    dangerWash: '#F7E3DE',
    success: '#1B6350',
    /** Presence dot, online. */
    presence: '#1B6350',
  },
  dark: {
    ground: '#0A1416',
    surface: '#111E20',
    surfaceRaised: '#16262A',
    ink: '#E7EFEE',
    inkMid: '#B3C4C4',
    inkSoft: '#839798',
    rule: '#24373A',
    ruleSoft: '#1B2C2F',
    accent: '#F0A355',
    accentInk: '#F6C08A',
    accentWash: '#2A1D10',
    bubbleSelf: '#1B3234',
    bubbleOther: '#16262A',
    danger: '#E8836A',
    dangerWash: '#2B1713',
    success: '#5FC2A2',
    presence: '#5FC2A2',
  },
} as const;

export const space = {
  0: 0,
  1: 4,
  2: 8,
  3: 12,
  4: 16,
  5: 20,
  6: 24,
  8: 32,
  10: 40,
  12: 48,
  16: 64,
} as const;

export const radius = {
  sm: 6,
  md: 10,
  lg: 14,
  xl: 20,
  /** Message bubbles and the record button. */
  bubble: 18,
  full: 9999,
} as const;

export const fontSize = {
  xs: 11,
  sm: 13,
  base: 15,
  md: 16,
  lg: 18,
  xl: 22,
  '2xl': 28,
  '3xl': 36,
} as const;

export const fontWeight = {
  regular: '400',
  medium: '500',
  semibold: '600',
  bold: '700',
} as const;

export const lineHeight = {
  tight: 1.2,
  snug: 1.35,
  normal: 1.5,
  relaxed: 1.65,
} as const;

/**
 * Motion. Springs rather than durations wherever something is being
 * physically moved — a bubble entering, a sheet rising — because the timing
 * then follows the distance travelled instead of a fixed clock.
 */
export const motion = {
  spring: {
    bubble: { stiffness: 420, damping: 32, mass: 0.8 },
    sheet: { stiffness: 320, damping: 34, mass: 1 },
  },
  duration: {
    /** Hover and focus states. */
    fast: 140,
    /** Colour and opacity transitions. */
    normal: 200,
    /** Layout changes. */
    slow: 320,
  },
  easing: {
    standard: [0.2, 0, 0, 1],
    exit: [0.4, 0, 1, 1],
  },
} as const;

export const layout = {
  /** Breakpoints in px. Three-pane above `desktop`, two-pane above `tablet`. */
  breakpoint: { tablet: 768, desktop: 1180 },
  navRailWidth: 72,
  conversationListWidth: 340,
  /** Chat column cap — long lines are as unreadable in a thread as in prose. */
  threadMaxWidth: 760,
} as const;

export const tokens = {
  color,
  space,
  radius,
  fontSize,
  fontWeight,
  lineHeight,
  motion,
  layout,
} as const;

export type Tokens = typeof tokens;
export type ColorScheme = keyof typeof color;
export type ColorToken = keyof typeof color.light;

export default tokens;
