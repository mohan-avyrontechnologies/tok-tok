/**
 * Running something when the app comes back.
 *
 * Exists because of a fifteen-second delay that was not a delay. A message
 * was measured leaving the server and reaching a socket client in 260–520ms
 * end to end, with the Redis fan-out and the WebSocket write costing a
 * millisecond between them — so nothing was slow. What was slow was the
 * thread *noticing*.
 *
 * The thread screen re-fetched on mount and on `epoch`, which bumps when the
 * socket reconnects. A thread is a pushed stack screen and stays mounted, and
 * the socket is deliberately disconnected when the app is backgrounded — so
 * the sequence was: phone in pocket, socket down, message arrives, push
 * notification read, app opened, and then the person watches an empty thread
 * until the socket has finished reconnecting. Against a cold free-tier
 * instance whose connect handler queries the database before accepting
 * anyone, that is seconds, and it looked exactly like a message in transit.
 *
 * `useFocusEffect` does not cover it: returning from the background is not a
 * navigation event, so the screen that was already focused never re-focuses.
 */
import { useEffect, useRef } from 'react';
import { AppState, type AppStateStatus } from 'react-native';

/**
 * Call `onForeground` each time the app becomes active again.
 *
 * Not on the first render — the caller is already loading for that — and only
 * on a real transition. Android reports `inactive` on the way past a
 * notification shade pull, and treating every `active` as a return would mean
 * re-fetching a thread because somebody glanced at their notifications.
 */
export function useAppForeground(onForeground: () => void): void {
  // Held in a ref so a caller can pass an inline closure without
  // re-subscribing on every render.
  const run = useRef(onForeground);
  run.current = onForeground;

  useEffect(() => {
    let previous: AppStateStatus = AppState.currentState;

    const subscription = AppState.addEventListener('change', (next) => {
      const returned = next === 'active' && previous !== 'active';
      previous = next;
      if (returned) run.current();
    });

    return () => subscription.remove();
  }, []);
}
