/**
 * The entry route.
 *
 * Renders nothing on purpose: the root navigator redirects as soon as the
 * session resolves, and anything drawn here would be visible for exactly one
 * frame before being replaced. The splash screen is still up at this point.
 */
import { View } from 'react-native';

import { useTheme } from '@/lib/theme';

export default function Index() {
  const theme = useTheme();
  return <View style={{ flex: 1, backgroundColor: theme.color.ground }} />;
}
