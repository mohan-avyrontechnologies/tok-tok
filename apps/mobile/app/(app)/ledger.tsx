/**
 * Money — who owes whom.
 *
 * A tab, because money is one of the two things people most reliably forget
 * and most reliably fall out over, and a feature you have to go looking for
 * is a feature nobody reconciles.
 *
 * The screen is deliberately two halves. **Balances** answer the question
 * somebody actually opens this for — "where do I stand with Hari" — in one
 * line per person, netted. **Entries** are the individual debts underneath,
 * where the money moves and where a wrong row gets corrected. Showing only
 * entries would make the reader do the arithmetic; showing only balances
 * would leave them no way to say "they gave me five hundred of it".
 *
 * Nothing here does arithmetic or decides phrasing. Every amount arrives
 * formatted and every balance arrives with its sentence already written,
 * because the direction of a debt is the one thing about money that is easy
 * to render backwards — and one wrong rendering has somebody chasing a friend
 * for money they themselves owe.
 */
import { useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button, EmptyState, Screen } from '@/components/ui';
import { bottomInset, useKeyboardHeight } from '@/lib/keyboard';
import { useLedger, type Direction, type Entry } from '@/lib/ledger';
import { useTheme, type as typeScale } from '@/lib/theme';

export default function LedgerScreen() {
  const theme = useTheme();
  const insets = useSafeAreaInsets();
  const keyboard = useKeyboardHeight();
  const flow = useLedger();
  const [adding, setAdding] = useState(false);
  const [showingClosed, setShowingClosed] = useState(false);

  const empty = !flow.loading && !flow.entries.length && !flow.closed.length;

  return (
    <Screen>
      <ScrollView
        contentContainerStyle={{
          padding: theme.space[5],
          paddingTop: insets.top + theme.space[4],
          paddingBottom: bottomInset({ keyboard, safeArea: insets.bottom }) + theme.space[8],
          gap: theme.space[5],
        }}
        refreshControl={
          <RefreshControl refreshing={flow.loading} onRefresh={() => void flow.refresh()} />
        }
        keyboardShouldPersistTaps="handled"
      >
        <View style={{ gap: 2 }}>
          <Text style={[typeScale.title, { color: theme.color.ink }]}>Money</Text>
          <Text style={[typeScale.label, { color: theme.color.inkSoft }]}>
            Who owes whom. Only you can see this.
          </Text>
        </View>

        {flow.error ? (
          <Text style={[typeScale.label, { color: theme.color.danger }]}>{flow.error}</Text>
        ) : null}

        {/* Balances first: one line per person, which is the question
            somebody opened this screen to answer. */}
        {flow.balances.length ? (
          <View style={{ gap: theme.space[2] }}>
            <Text style={[typeScale.label, { color: theme.color.ink }]}>Where you stand</Text>
            {flow.balances.map((balance) => (
              <View
                key={`${balance.counterparty_id ?? balance.counterparty_name}-${balance.currency}`}
                style={{
                  paddingVertical: theme.space[3],
                  paddingHorizontal: theme.space[4],
                  borderRadius: theme.radius.lg,
                  backgroundColor:
                    balance.net_minor > 0 ? theme.color.accentWash : theme.color.surface,
                  borderWidth: 1,
                  borderColor: balance.net_minor > 0 ? theme.color.accent : theme.color.rule,
                }}
              >
                {/* The sentence as the server wrote it. Not assembled here
                    from a name and a signed number — that assembly is the
                    one place a direction gets flipped. */}
                <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>
                  {balance.summary}
                </Text>
                <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
                  {balance.entries === 1 ? '1 entry' : `${balance.entries} entries`}
                </Text>
              </View>
            ))}
          </View>
        ) : null}

        {empty ? (
          <EmptyState
            title="Nothing owed either way"
            detail="Record a conversation about money, or add one yourself. Tok-Tok writes down what it is sure of and tells you each time."
          />
        ) : null}

        {flow.entries.length ? (
          <View style={{ gap: theme.space[2] }}>
            <Text style={[typeScale.label, { color: theme.color.ink }]}>Open</Text>
            {flow.entries.map((entry) => (
              <Row key={entry.id} entry={entry} flow={flow} />
            ))}
          </View>
        ) : null}

        {flow.closed.length ? (
          <View style={{ gap: theme.space[2] }}>
            <Pressable onPress={() => setShowingClosed((shown) => !shown)} hitSlop={8}>
              <Text style={[typeScale.label, { color: theme.color.accent }]}>
                {showingClosed ? 'Hide settled' : `Settled and removed (${flow.closed.length})`}
              </Text>
            </Pressable>
            {showingClosed &&
              flow.closed.map((entry) => <Row key={entry.id} entry={entry} flow={flow} />)}
          </View>
        ) : null}

        {adding ? (
          <AddEntry flow={flow} onDone={() => setAdding(false)} />
        ) : (
          <Button label="Add an entry" variant="ghost" onPress={() => setAdding(true)} />
        )}
      </ScrollView>
    </Screen>
  );
}

function Row({ entry, flow }: { entry: Entry; flow: ReturnType<typeof useLedger> }) {
  const theme = useTheme();
  const [paying, setPaying] = useState(false);
  const [part, setPart] = useState('');
  const [busy, setBusy] = useState(false);

  const closed = entry.state !== 'open';
  const mine = entry.direction === 'owed_by_me';

  async function act(action: 'pay' | 'settle' | 'reopen' | 'undo' | 'delete', amount?: string) {
    setBusy(true);
    await flow.act(entry, action, amount);
    setBusy(false);
    setPaying(false);
    setPart('');
  }

  return (
    <View
      style={{
        gap: theme.space[3],
        padding: theme.space[4],
        borderRadius: theme.radius.lg,
        borderWidth: 1,
        borderColor: theme.color.rule,
        backgroundColor: theme.color.surface,
        opacity: closed ? 0.6 : 1,
      }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'baseline', gap: theme.space[2] }}>
        <Text style={[typeScale.bodyMedium, { color: theme.color.ink, flex: 1 }]}>
          {/* Direction in words, not a colour or a sign. A red number means
              different things to different people; "You owe" does not. */}
          {mine ? `You owe ${entry.counterparty_name}` : `${entry.counterparty_name} owes you`}
        </Text>
        <Text
          style={[typeScale.bodyMedium, { color: theme.color.ink, fontVariant: ['tabular-nums'] }]}
        >
          {entry.outstanding}
        </Text>
      </View>

      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        {[
          entry.note,
          entry.due_text,
          // Only once some of it has been paid: on an untouched entry the
          // outstanding amount above is already the whole story.
          entry.paid_minor > 0 ? `part paid of ${entry.amount}` : null,
          entry.state === 'settled' ? 'Settled' : entry.state === 'void' ? 'Removed' : null,
          // Where it came from, when nobody wrote it. A debt somebody does
          // not remember recording is exactly the row they need to check.
          entry.auto ? 'Noted from a recording' : null,
        ]
          .filter(Boolean)
          .join(' · ')}
      </Text>

      {/* The quoted words, for an entry the product wrote itself. "Why does
          my ledger think this" is the first question anybody asks about
          money, and the answer is a quote. */}
      {entry.auto && entry.evidence ? (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft, fontStyle: 'italic' }]}>
          “{entry.evidence}”
        </Text>
      ) : null}

      {paying ? (
        <View style={{ gap: theme.space[2] }}>
          <TextInput
            autoFocus
            value={part}
            onChangeText={setPart}
            placeholder={`How much of ${entry.outstanding}?`}
            placeholderTextColor={theme.color.inkSoft}
            keyboardType="decimal-pad"
            style={[
              typeScale.body,
              {
                minHeight: 48,
                color: theme.color.ink,
                backgroundColor: theme.color.ground,
                borderRadius: theme.radius.md,
                borderWidth: 1,
                borderColor: theme.color.rule,
                paddingHorizontal: theme.space[4],
              },
            ]}
          />
          <Button
            label="Record payment"
            disabled={!part.trim() || busy}
            onPress={() => void act('pay', part.trim())}
          />
          <Button label="Cancel" variant="ghost" onPress={() => setPaying(false)} />
        </View>
      ) : (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: theme.space[2] }}>
          {/* Undo first, and only while the server says it still means
              something. A debt that appeared on its own is the row somebody
              is most likely to be reaching for. */}
          {entry.undoable && (
            <RowAction label="Undo" onPress={() => void act('undo')} disabled={busy} />
          )}
          {!closed && (
            <RowAction label="Settled" onPress={() => void act('settle')} disabled={busy} />
          )}
          {!closed && (
            <RowAction label="Part paid" onPress={() => setPaying(true)} disabled={busy} />
          )}
          {entry.state === 'settled' && (
            <RowAction label="Reopen" onPress={() => void act('reopen')} disabled={busy} />
          )}
          <RowAction label="Delete" onPress={() => void act('delete')} disabled={busy} />
        </View>
      )}
    </View>
  );
}

function RowAction({
  label,
  onPress,
  disabled,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={disabled}
      hitSlop={6}
      style={{
        minHeight: 44,
        justifyContent: 'center',
        paddingHorizontal: theme.space[4],
        borderRadius: theme.radius.full,
        borderWidth: 1,
        borderColor: theme.color.rule,
        opacity: disabled ? 0.5 : 1,
      }}
    >
      <Text style={[typeScale.caption, { color: theme.color.inkMid }]}>{label}</Text>
    </Pressable>
  );
}

function AddEntry({ flow, onDone }: { flow: ReturnType<typeof useLedger>; onDone: () => void }) {
  const theme = useTheme();
  const [direction, setDirection] = useState<Direction>('owed_to_me');
  const [amount, setAmount] = useState('');
  const [who, setWho] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true);
    const failed = await flow.add({
      direction,
      amount: amount.trim(),
      counterparty_name: who.trim(),
      note: note.trim() || null,
    });
    setBusy(false);
    if (!failed) {
      onDone();
    }
  }

  const field = {
    minHeight: 48,
    color: theme.color.ink,
    backgroundColor: theme.color.ground,
    borderRadius: theme.radius.md,
    borderWidth: 1,
    borderColor: theme.color.rule,
    paddingHorizontal: theme.space[4],
  };

  return (
    <View
      style={{
        gap: theme.space[3],
        padding: theme.space[4],
        borderRadius: theme.radius.lg,
        borderWidth: 1,
        borderColor: theme.color.rule,
        backgroundColor: theme.color.surface,
      }}
    >
      {/* Direction before amount, on purpose. It is the field that decides
          what the entry means, and asking for it first stops somebody typing
          a number into a form whose sense they have not chosen yet. */}
      <View style={{ flexDirection: 'row', gap: theme.space[2] }}>
        {(
          [
            ['owed_to_me', 'They owe me'],
            ['owed_by_me', 'I owe them'],
          ] as const
        ).map(([value, label]) => (
          <Pressable
            key={value}
            accessibilityRole="radio"
            accessibilityState={{ selected: direction === value }}
            onPress={() => setDirection(value)}
            style={{
              flex: 1,
              minHeight: 44,
              alignItems: 'center',
              justifyContent: 'center',
              borderRadius: theme.radius.full,
              borderWidth: 1,
              borderColor: direction === value ? theme.color.accent : theme.color.rule,
              backgroundColor: direction === value ? theme.color.accentWash : theme.color.surface,
            }}
          >
            <Text style={[typeScale.caption, { color: theme.color.ink }]}>{label}</Text>
          </Pressable>
        ))}
      </View>

      <TextInput
        value={who}
        onChangeText={setWho}
        placeholder="Who"
        placeholderTextColor={theme.color.inkSoft}
        maxLength={120}
        style={[typeScale.body, field]}
      />
      <TextInput
        value={amount}
        onChangeText={setAmount}
        placeholder="How much"
        placeholderTextColor={theme.color.inkSoft}
        keyboardType="decimal-pad"
        style={[typeScale.body, field]}
      />
      <TextInput
        value={note}
        onChangeText={setNote}
        placeholder="What for (optional)"
        placeholderTextColor={theme.color.inkSoft}
        maxLength={200}
        style={[typeScale.body, field]}
      />
      <Button
        label="Save"
        disabled={!amount.trim() || !who.trim() || busy}
        onPress={() => void save()}
      />
      <Button label="Cancel" variant="ghost" onPress={onDone} />
    </View>
  );
}
