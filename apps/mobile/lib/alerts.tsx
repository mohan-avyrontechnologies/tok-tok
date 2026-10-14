/**
 * Deciding what is worth interrupting someone for.
 *
 * The socket reports everything that happens. Almost none of it deserves a
 * banner, and the rules for the rest are short enough to state:
 *
 * - Not your own messages. You know what you just sent.
 * - Not the thread you are looking at. It is already on screen.
 * - Reminders always, because a reminder that can be missed is not one.
 *
 * Reminders get a banner *and* a local alarm, and the two are not redundant:
 * the alarm is Android's, survives the app being killed, and makes a sound;
 * the banner is for the case where the app is open and a system notification
 * for something already visible would be noise. `alarms.presentEvenWhenOpen`
 * is what stops them colliding.
 */

import { useRouter, usePathname } from 'expo-router';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { AppState } from 'react-native';

import { Banner, type BannerMessage } from '@/components/banner';

import * as alarms from './alarms';
import { useAuth } from './auth';
import { useSocketEvent } from './socket';

interface AlertsValue {
  /** Raise a banner from anywhere — used by flows the socket cannot see. */
  announce: (message: BannerMessage) => void;
}

const AlertsContext = createContext<AlertsValue | null>(null);

export function AlertsProvider({ children }: { children: ReactNode }) {
  const [message, setMessage] = useState<BannerMessage | null>(null);
  const router = useRouter();
  const pathname = usePathname();
  const { user } = useAuth();

  const announce = useCallback((next: BannerMessage) => setMessage(next), []);

  useSocketEvent(
    'message:new',
    useCallback(
      (payload) => {
        // Your own message, echoed back to every device you are signed in
        // on. Announcing it would be telling you what you just did.
        if (payload.sender_id && user && payload.sender_id === user.id) return;

        // Already reading this thread. The message is arriving in front of
        // them; a banner over the top of it is in the way.
        if (pathname.includes(payload.conversation_id)) return;

        setMessage({
          id: payload.id,
          title: 'New message',
          body:
            payload.body?.trim() ||
            (payload.type === 'voice'
              ? 'Sent you a voice message'
              : payload.type === 'image'
                ? 'Sent you an image'
                : 'Sent you a file'),
          href: `/thread/${payload.conversation_id}`,
          tone: 'message',
        });
      },
      [pathname, user],
    ),
  );

  useSocketEvent(
    'reminder:due',
    useCallback((payload) => {
      setMessage({
        id: payload.reminder_id,
        title: payload.title || 'Reminder',
        body: payload.due_label,
        href: '/reminders',
        tone: 'reminder',
      });
    }, []),
  );

  // A reminder changed somewhere else — completed on the web app, snoozed on
  // another phone. No banner: it is not news, it is bookkeeping. But the
  // alarm this device is holding is now wrong, and the list refresh that
  // would have corrected it only happens on the reminders screen.
  useSocketEvent(
    'reminder:changed',
    useCallback(() => {
      void alarms.resync();
    }, []),
  );

  /**
   * Rebuild this phone's alarms on launch and on every return to the app.
   *
   * Without this the only things that re-armed them were opening the
   * reminders tab and a `reminder:changed` arriving over a live socket —
   * so a reminder created on another device, or on the web, had no alarm
   * here at all until somebody happened to visit that screen. The reminder
   * was in the list, the row was correct, and the phone simply never rang.
   *
   * Also the repair for everything that drops a schedule without saying so:
   * a reinstall, a restore from backup, Android force-stopping the app
   * (which cancels its alarms until the app is next launched), and a system
   * update. Reboot is already handled — expo-notifications registers a
   * BOOT_COMPLETED receiver that reschedules — but force-stop is not, and
   * force-stop is the one people do by hand.
   *
   * Cheap and idempotent: one request, and `sync` only touches alarms that
   * differ. Failures are swallowed inside `resync`, which is right for
   * something nobody asked for that runs on every foreground.
   */
  useEffect(() => {
    if (!user) return undefined;

    /**
     * Rebuild the alarms, and collect what people pressed while the app was
     * not running.
     *
     * The drain is not optional and is the easier of the two to leave out,
     * because nothing fails without it. Done and Snooze on a native alarm
     * are handled by a foreground service with no JavaScript alive — the
     * sound stops either way, and the server only hears about it here. Left
     * out, every reminder dealt with on a closed phone stays open and rings
     * again the next day.
     *
     * Drained before the resync rather than after: the resync asks the
     * server for the list, and it should ask after being told what changed.
     */
    const catchUp = async () => {
      await alarms.drainRingerActions();
      await alarms.resync();
    };

    void catchUp();
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active') void catchUp();
    });

    // A ring that happens with the app already open, so the banner appears
    // at the same moment the phone starts making noise rather than on the
    // next foreground.
    const ringing = alarms.watchRinger((reminderId) => {
      setMessage({
        id: reminderId,
        title: 'Reminder',
        body: 'Due now',
        href: '/reminders',
        tone: 'reminder',
      });
    });

    return () => {
      subscription.remove();
      ringing();
    };
  }, [user]);

  const value = useMemo(() => ({ announce }), [announce]);

  return (
    <AlertsContext.Provider value={value}>
      {children}
      <Banner
        message={message}
        onDismiss={() => setMessage(null)}
        onPress={(shown) => {
          if (shown.href) router.push(shown.href as never);
        }}
      />
    </AlertsContext.Provider>
  );
}

export function useAlerts(): AlertsValue {
  const context = useContext(AlertsContext);
  if (!context) throw new Error('useAlerts must be used inside AlertsProvider.');
  return context;
}
