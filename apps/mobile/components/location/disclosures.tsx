/**
 * The two screens Google Play reviews, and the words on them.
 *
 * These are not confirmation dialogs. They are *prominent disclosures*, a
 * specific thing the Play policy requires before any location prompt, and
 * the rules about them are unusually literal:
 *
 *  - they must appear in the app, before the system dialog, and a link to a
 *    privacy policy does not count;
 *  - the background one must say that location is collected **even when the
 *    app is closed or not in use**, in those terms;
 *  - both buttons must be real. A disclosure whose only option is "Continue"
 *    is not consent, and a review will say so;
 *  - they must not be bundled with any other permission or agreement.
 *
 * The text here is quoted verbatim in `docs/play-background-location.md`,
 * which is what gets submitted. If the two ever disagree, this file is the
 * truth and that one is stale — a declaration that has drifted from the app
 * is worse than one never made, because the next review compares the form
 * against a screen recording.
 *
 * ## Why these are components and not an Alert
 *
 * `Alert.alert` cannot be screen-recorded reliably across OEM skins, cannot
 * be styled to show which feature is asking, and on some devices dismisses
 * on an outside tap — which is neither acceptance nor refusal, and would
 * leave the flow in a state the reducer has no event for. A view we own has
 * exactly two exits.
 */
import { Text, View } from 'react-native';

import { Button } from '@/components/ui';
import { useTheme, type as typeScale } from '@/lib/theme';

interface DisclosureProps {
  onAccept: () => void;
  onDecline: () => void;
}

function Shell({
  title,
  children,
  onAccept,
  onDecline,
}: DisclosureProps & { title: string; children: React.ReactNode }) {
  const theme = useTheme();
  return (
    <View
      style={{
        flex: 1,
        justifyContent: 'center',
        gap: theme.space[4],
        backgroundColor: theme.color.ground,
        padding: theme.space[6],
      }}
    >
      <Text style={[typeScale.title, { color: theme.color.ink }]}>{title}</Text>
      {children}
      <View style={{ gap: theme.space[3], marginTop: theme.space[2] }}>
        <Button label="Continue" onPress={onAccept} />
        {/* Second, and a real exit rather than a formality. A disclosure
            with one button is not consent, and a review will say so. */}
        <Button label="Not now" variant="ghost" onPress={onDecline} />
      </View>
    </View>
  );
}

/**
 * Shown before the first location prompt of all.
 *
 * Deliberately says what is *not* collected as well as what is. "Nothing is
 * recorded until you turn it on" is true — there is no settings row for
 * somebody who has never opened the feature, and no row means no collection.
 */
export function ForegroundDisclosure({ onAccept, onDecline }: DisclosureProps) {
  const theme = useTheme();
  return (
    <Shell title="Tok-Tok needs your location" onAccept={onAccept} onDecline={onDecline}>
      <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
        To share where you are in a chat, and to remind you when you reach or leave a place.
      </Text>
      <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
        Your location is only collected while you are using one of these features. Nothing is
        recorded until you turn it on.
      </Text>
    </Shell>
  );
}

/**
 * Shown before the background prompt, and only after foreground was granted.
 *
 * The bold sentence is the one the policy requires. It is deliberately not
 * softened, not shortened, and not placed behind a "learn more" — all three
 * are rejection reasons.
 */
export function BackgroundDisclosure({ onAccept, onDecline }: DisclosureProps) {
  const theme = useTheme();
  return (
    <Shell title="Keep working when Tok-Tok is closed" onAccept={onAccept} onDecline={onDecline}>
      <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
        To keep a live share updating after you put your phone away, and to fire place reminders
        while you are on your way, Tok-Tok{' '}
        <Text style={{ color: theme.color.ink, fontWeight: '700' }}>
          collects location data even when the app is closed or not in use
        </Text>
        .
      </Text>
      <Text style={[typeScale.body, { color: theme.color.inkMid }]}>
        You can stop a live share at any time, and turn this off in Settings → Location.
      </Text>
    </Shell>
  );
}

/**
 * What to say when somebody has declined, which is not an error state.
 *
 * Declining the background ask leaves a working app: pins and live shares
 * while it is open. Telling somebody a feature is unavailable while it is in
 * fact running is worse than saying nothing, so this names exactly what is
 * missing and what still works.
 */
export function RefusedNotice({
  background,
  onOpenSettings,
  onDismiss,
}: {
  /** True when only the background half was refused. */
  background: boolean;
  onOpenSettings: () => void;
  onDismiss: () => void;
}) {
  const theme = useTheme();
  return (
    <View
      style={{
        gap: theme.space[3],
        padding: theme.space[4],
        backgroundColor: theme.color.accentWash,
        borderRadius: theme.radius.sm,
      }}
    >
      <Text style={[typeScale.body, { color: theme.color.ink }]}>
        {background
          ? 'Live sharing will stop when you close Tok-Tok, and place reminders will not fire.'
          : 'Tok-Tok cannot use your location.'}
      </Text>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        {background
          ? 'You can still share a pin, and share live while the app is open.'
          : 'Everything else in Tok-Tok works as usual.'}
      </Text>
      <Button label="Open phone settings" onPress={onOpenSettings} />
      <Button label="Not now" variant="ghost" onPress={onDismiss} />
    </View>
  );
}
