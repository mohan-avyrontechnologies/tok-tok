/**
 * The visual identity, read straight from `@toktok/tokens`.
 *
 * Not one colour is invented here. The tokens package was written so that web
 * consumes it as CSS custom properties and native consumes the same objects
 * directly — a StyleSheet cannot read a CSS variable, which is the whole
 * reason those values live outside the Tailwind config. So the two apps stay
 * the same product rather than two designs that happen to share a name.
 */
import { useMemo } from 'react';
import { useColorScheme } from 'react-native';
import tokens, {
  color,
  fontSize,
  radius,
  space,
  type ColorScheme,
  type ColorToken,
} from '@toktok/tokens';

/**
 * The palette, widened to `string`.
 *
 * The tokens are declared `as const`, so `color.light.ground` is the literal
 * `"#EFF3F3"` and `color.dark.ground` is a different literal — which means the
 * two palettes are not assignable to each other and neither can stand for
 * "whichever one is active". Widening once here is what lets every component
 * take a colour without caring which scheme produced it.
 */
export type Palette = Record<ColorToken, string>;

export interface Theme {
  scheme: ColorScheme;
  color: Palette;
  space: typeof space;
  radius: typeof radius;
  fontSize: typeof fontSize;
  motion: (typeof tokens)['motion'];
  /** Elevation that reads correctly on both grounds — a dark surface cannot
   *  cast a believable shadow, so depth there comes from a lighter fill. */
  shadow: {
    card: object;
    sheet: object;
  };
}

function shadows(scheme: ColorScheme) {
  if (scheme === 'dark') {
    // Shadows are close to invisible on a near-black ground; elevation is
    // carried by `surfaceRaised` instead. A token elevation keeps Android's
    // shadow from disappearing entirely on pressed states.
    return {
      card: { elevation: 0 },
      sheet: { elevation: 2 },
    };
  }
  return {
    card: {
      shadowColor: '#0D1B1E',
      shadowOpacity: 0.06,
      shadowRadius: 10,
      shadowOffset: { width: 0, height: 2 },
      elevation: 2,
    },
    sheet: {
      shadowColor: '#0D1B1E',
      shadowOpacity: 0.12,
      shadowRadius: 24,
      shadowOffset: { width: 0, height: -2 },
      elevation: 12,
    },
  };
}

/**
 * Follows the system setting. `userInterfaceStyle: "automatic"` in app.json is
 * the other half — without it Android reports light for ever and the dark
 * palette would be dead code.
 */
export function useTheme(): Theme {
  const scheme: ColorScheme = useColorScheme() === 'dark' ? 'dark' : 'light';

  return useMemo(
    () => ({
      scheme,
      color: color[scheme],
      space,
      radius,
      fontSize,
      motion: tokens.motion,
      shadow: shadows(scheme),
    }),
    [scheme],
  );
}

/**
 * Type scale. Line heights come from the token ratios rather than being typed
 * out per style, so a change to the scale moves every screen at once.
 */
export const type = {
  display: { fontSize: fontSize['2xl'], fontWeight: '700' as const, lineHeight: fontSize['2xl'] * 1.2 },
  title: { fontSize: fontSize.xl, fontWeight: '700' as const, lineHeight: fontSize.xl * 1.2 },
  heading: { fontSize: fontSize.lg, fontWeight: '600' as const, lineHeight: fontSize.lg * 1.35 },
  body: { fontSize: fontSize.base, fontWeight: '400' as const, lineHeight: fontSize.base * 1.5 },
  bodyMedium: { fontSize: fontSize.base, fontWeight: '500' as const, lineHeight: fontSize.base * 1.5 },
  label: { fontSize: fontSize.sm, fontWeight: '500' as const, lineHeight: fontSize.sm * 1.35 },
  caption: { fontSize: fontSize.xs, fontWeight: '400' as const, lineHeight: fontSize.xs * 1.35 },
} as const;

export { tokens };
