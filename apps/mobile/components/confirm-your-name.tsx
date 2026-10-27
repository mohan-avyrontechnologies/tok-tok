/**
 * "Is this your name?" — asked once, of the accounts whose name was guessed.
 *
 * Every account that predates the first/last split has one name string, and
 * the migration cut it at its first space. That is right far more often than
 * it is wrong, and the two ways it goes wrong cannot be fixed from the
 * server:
 *
 *     "Abhilash Kumar"    -> "Abhilash" + "Kumar"        correct
 *     "Mary Jane Watson"  -> "Mary"     + "Jane Watson"  wrong half
 *     "Hari anna"         -> "Hari"     + "anna"         not a surname at all
 *
 * ## Why this is worth a modal
 *
 * Because the full name is a *matching* surface now, not a label. It is what
 * the product compares two Haris with when a recording says "Hari" — so a
 * wrong split is not a cosmetic oddity in Settings, it is a disambiguator
 * built on a coin toss. A guess that nobody has checked should not be the
 * thing deciding whose list a task lands on.
 *
 * It is also why the prompt is at launch rather than in Settings: a wrong
 * split does its damage before anybody goes looking for it.
 *
 * ## Asked once
 *
 * `names_confirmed_at` is the whole mechanism, and it lives on the server.
 * Null means nobody has checked; saving stamps it; the prompt never returns.
 * Deliberately not a local flag — a device-local "dismissed" would ask again
 * on a new phone and, worse, would let somebody dismiss the question while
 * leaving the wrong name in place for the resolver to use.
 *
 * There is no skip. One field is already filled in and the answer is almost
 * always "yes" — the work is a single tap, and a dismissible prompt about a
 * name is one nobody would ever come back to.
 */
import { useState } from 'react';
import { Modal, Text, View } from 'react-native';

import { Button, Field, Screen } from '@/components/ui';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useTheme, type as typeScale } from '@/lib/theme';

export function ConfirmYourName() {
  const theme = useTheme();
  const { user, updateUser } = useAuth();

  // Seeded from the guess, which is the point: the common answer is "yes",
  // and a blank form would make confirming a correct split as much work as
  // fixing a wrong one.
  const [first, setFirst] = useState(user?.first_name ?? '');
  const [last, setLast] = useState(user?.last_name ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Only while the server says nobody has checked. `user` being null means
  // the session is still loading, which is not the same as confirmed.
  const asking = user != null && user.names_confirmed_at == null;

  async function save() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const { data, error: refused } = await api.PATCH('/v1/users/me', {
        body: {
          first_name: first.trim(),
          // Explicitly null rather than omitted when it is empty. Omitting
          // means "leave it alone" on this endpoint, and leaving it alone is
          // exactly what somebody clearing a wrongly-invented surname is
          // trying not to do.
          last_name: last.trim() || null,
        },
      });
      if (refused || !data) {
        setError('That could not be saved. Check your connection and try again.');
        return;
      }
      // Locally too, so the modal closes without waiting for a refetch.
      updateUser(data);
    } catch {
      setError('Could not reach Tok-Tok. Check your connection.');
    } finally {
      setBusy(false);
    }
  }

  if (!asking) return null;

  return (
    <Modal visible animationType="slide" presentationStyle="formSheet">
      <Screen>
        <View style={{ gap: theme.space[4] }}>
          <View style={{ gap: theme.space[2] }}>
            <Text style={[typeScale.title, { color: theme.color.ink }]}>Is this your name?</Text>
            {/* Says why, because "confirm your name" with no reason reads as
                paperwork. The reason is a good one and it is the only thing
                that makes the next tap feel worth making. */}
            <Text style={[typeScale.body, { color: theme.color.inkSoft }]}>
              Tok-Tok split your name in two so it can tell you apart from anyone who shares your
              first name. Check it got the halves right.
            </Text>
          </View>

          <Field
            label="First name"
            value={first}
            onChangeText={setFirst}
            placeholder="What people call you"
            autoCapitalize="words"
            autoComplete="given-name"
          />

          <Field
            label="Last name"
            value={last}
            onChangeText={setLast}
            placeholder="Leave blank if you only have one name"
            autoCapitalize="words"
            autoComplete="family-name"
          />

          <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
            Your first name is what shows on messages and tasks. The full name is only used when
            two people need telling apart.
          </Text>

          {error && (
            <Text style={[typeScale.label, { color: theme.color.danger }]}>{error}</Text>
          )}

          <Button
            label={busy ? 'Saving…' : 'That is right'}
            onPress={() => void save()}
            disabled={busy || first.trim().length === 0}
          />
        </View>
      </Screen>
    </Modal>
  );
}
