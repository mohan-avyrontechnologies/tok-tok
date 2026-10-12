/**
 * The entry route.
 *
 * Renders nothing on purpose: the root navigator redirects as soon as the
 * session resolves, and anything drawn here would be visible for exactly one
 * frame before being replaced.
 *
 * It used to say "the splash screen is still up at this point", and that
 * stopped being true. Once the launch resolved from the keychain instead of
 * the network the splash lifted in milliseconds, and a redirect rule that
 * only moved people *out of the auth group* left a signed-in person sitting
 * here looking at this View. It was a blank screen for five minutes with
 * nothing in any log, because nothing had failed.
 *
 * `landingFor` in `lib/session.ts` is what makes the redirect unconditional
 * now. This file stays empty, but it is no longer empty *behind* anything —
 * so if a redirect is ever missed again, this is what somebody sees.
 */
import { View } from 'react-native';

import { useTheme } from '@/lib/theme';

export default function Index() {
  const theme = useTheme();
  return <View style={{ flex: 1, backgroundColor: theme.color.ground }} />;
}
