/**
 * The R1 measurement, as a card a person can run mid-call.
 *
 * This is a diagnostic shipped ahead of the feature it decides. Path B of
 * call-aware recording records from the microphone on speakerphone, and on
 * some phones Android hands apps silence instead of microphone audio while a
 * call is up — with no error, no documentation, and no way to know except to
 * stand on a real call and measure. This card is that measurement.
 *
 * It stays in the build after the decision too: a future firmware update can
 * change the answer, and "the test says this phone can't" is a better support
 * conversation than a recording of nothing.
 *
 * The flow it asks of the person — call someone, speakerphone on, run the
 * test, speak — is exactly Path B's recording posture, which is what makes
 * the measurement transferable.
 */
import { useCallback, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';

import {
  getCallAwareness,
  probeMicDuringCall,
  PROBE_ERRORS,
  probeSentence,
  requestCallAwareness,
} from '@/lib/call-awareness';
import { useTheme, type as typeScale } from '@/lib/theme';

export function CallRecordingProbe() {
  const theme = useTheme();
  const [running, setRunning] = useState(false);
  const [outcome, setOutcome] = useState<string | null>(null);
  // The raw numbers ride along for the report back: "alive" is a decision,
  // "peak 8123" is evidence.
  const [detail, setDetail] = useState<string | null>(null);

  const run = useCallback(async () => {
    if (running) return;
    setRunning(true);
    setOutcome(null);
    setDetail(null);
    try {
      // The probe needs READ_PHONE_STATE for nothing — RECORD_AUDIO is the
      // one that matters and the app already asks for it elsewhere — but
      // requesting awareness here exercises W1's ladder on a real device,
      // which is the other half of what this early build exists to verify.
      const awareness = await requestCallAwareness();
      const result = await probeMicDuringCall();
      setOutcome(probeSentence(result));
      setDetail(
        `peak ${result.peak} · rms ${Math.round(result.rms)} · ` +
          `${result.durationMs} ms · mode ${result.audioMode} · ` +
          `speaker ${result.speakerphoneOn ? 'on' : 'off'} · ` +
          `perms ps=${awareness.phoneState ? 1 : 0} cl=${awareness.callLog ? 1 : 0} ct=${awareness.contacts ? 1 : 0}`,
      );
    } catch (refused) {
      const code =
        refused instanceof Error && 'code' in refused
          ? String((refused as { code?: unknown }).code ?? '')
          : '';
      const reason = refused instanceof Error ? refused.message : String(refused);
      // The native side rejects with the reason in the message; map the known
      // ones to sentences, and show the raw reason for anything novel —
      // during a diagnostic, an unexplained code beats a vague apology.
      const known = Object.keys(PROBE_ERRORS).find((key) => reason.includes(key));
      setOutcome(known ? PROBE_ERRORS[known] : `The test could not run: ${reason}`);
      if (code) setDetail(code);
    } finally {
      setRunning(false);
    }
  }, [running]);

  if (Platform.OS !== 'android') return null;

  return (
    <View
      style={{
        gap: theme.space[2],
        backgroundColor: theme.color.surface,
        borderWidth: 1,
        borderColor: theme.color.rule,
        borderRadius: theme.radius.lg,
        padding: theme.space[4],
      }}
    >
      <Text style={[typeScale.bodyMedium, { color: theme.color.ink }]}>Call recording test</Text>
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        Checks whether this phone lets Tok-Tok hear anything during a call. Call someone, put the
        call on speaker, then run this and speak normally for five seconds.
      </Text>

      <Pressable
        disabled={running}
        onPress={() => void run()}
        accessibilityRole="button"
        accessibilityState={{ disabled: running }}
        style={{
          minHeight: 44,
          justifyContent: 'center',
          alignItems: 'center',
          borderRadius: theme.radius.md,
          borderWidth: 1,
          borderColor: theme.color.accent,
          paddingVertical: theme.space[2],
        }}
      >
        <Text style={[typeScale.label, { color: theme.color.accent }]}>
          {running ? 'Listening for five seconds…' : 'Run the test'}
        </Text>
      </Pressable>

      {outcome && (
        <Text style={[typeScale.label, { color: theme.color.ink }]}>{outcome}</Text>
      )}
      {detail && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>{detail}</Text>
      )}
    </View>
  );
}
