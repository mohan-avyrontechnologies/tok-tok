/**
 * The device's socket, against the same gateway the web app uses.
 *
 * Event names and payloads come from `@toktok/contracts`, generated from the
 * Pydantic models in `toktok/realtime/events.py` — so this client and the web
 * client speak one vocabulary, and a renamed field fails the build in both.
 *
 * The native-specific part is AppState. A browser tab that is hidden still
 * holds its socket; a phone that is backgrounded has its connection torn down
 * by the OS without telling the JS layer, which leaves a socket that looks
 * connected and silently delivers nothing. Disconnecting on background and
 * reconnecting on foreground makes that transition explicit, and the epoch
 * bump on reconnect is what tells every screen to re-fetch what it missed.
 */
import type { ClientEvents, ServerEvents } from '@toktok/contracts';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { AppState } from 'react-native';
import { io, type Socket } from 'socket.io-client';

import { useAuth } from './auth';
import { SOCKET_PATH, WS_URL } from './config';
import { getAccessToken } from './session';

type TypedSocket = Socket<
  { [K in keyof ServerEvents]: (payload: ServerEvents[K]) => void },
  { [K in keyof ClientEvents]: (payload: ClientEvents[K], ack: (r: Ack) => void) => void }
>;

export interface Ack {
  ok: boolean;
  /** Present when ok is false: a sentence to show the user. */
  code?: string;
  message?: string;
  /** Present when ok is true: whatever the handler produced. */
  data?: unknown;
  created?: boolean;
}

export type ConnectionState = 'connecting' | 'connected' | 'offline';

interface SocketContextValue {
  socket: TypedSocket | null;
  state: ConnectionState;
  /** Increments on every successful (re)connect, so views can resync. */
  epoch: number;
  emit: <E extends keyof ClientEvents>(event: E, payload: ClientEvents[E]) => Promise<Ack>;
}

const SocketContext = createContext<SocketContextValue | null>(null);

const ACK_TIMEOUT_MS = 10_000;

export function SocketProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const [state, setState] = useState<ConnectionState>('connecting');
  const [epoch, setEpoch] = useState(0);
  const socketRef = useRef<TypedSocket | null>(null);
  // Mirrors socketRef for the context value, which needs a real state change
  // to propagate a newly created socket to subscribers.
  const [, setTick] = useState(0);

  useEffect(() => {
    if (status !== 'authenticated') {
      socketRef.current?.disconnect();
      socketRef.current = null;
      setState('offline');
      return;
    }

    const socket: TypedSocket = io(WS_URL, {
      path: SOCKET_PATH,
      // WebSocket only. The polling fallback exists for browsers behind
      // proxies that block upgrades; on a phone it mostly serves to mask a
      // misconfigured host behind a slow, chatty transport.
      transports: ['websocket'],
      // Read the token fresh on every attempt. A reconnect after the access
      // token rotated must not present the expired one it was created with.
      auth: (cb) => cb({ token: getAccessToken() }),
      reconnection: true,
      reconnectionDelay: 500,
      reconnectionDelayMax: 5_000,
      timeout: 10_000,
    });

    socket.on('connect', () => {
      setState('connected');
      // Bumped after connect, not on mount: every view that syncs on epoch
      // change then re-fetches what it missed while the socket was down.
      setEpoch((value) => value + 1);
    });
    socket.on('disconnect', () => setState('connecting'));
    socket.on('connect_error', () => setState('offline'));

    socketRef.current = socket;
    setTick((n) => n + 1);

    return () => {
      socket.removeAllListeners();
      socket.disconnect();
      socketRef.current = null;
    };
  }, [status]);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (next) => {
      const socket = socketRef.current;
      if (!socket) return;
      if (next === 'active') {
        if (!socket.connected) {
          setState('connecting');
          socket.connect();
        }
      } else if (next === 'background') {
        // Android will kill the connection for us; doing it deliberately
        // means the reconnect is ours to time rather than a surprise.
        socket.disconnect();
      }
    });
    return () => subscription.remove();
  }, []);

  const emit = useCallback(
    async <E extends keyof ClientEvents>(event: E, payload: ClientEvents[E]): Promise<Ack> => {
      const socket = socketRef.current;
      if (!socket?.connected) {
        return { ok: false, code: 'offline', message: 'Not connected.' };
      }
      try {
        // timeout() so a lost ack surfaces as a failure the composer can
        // retry, rather than a message stuck pending for ever.
        const untyped = socket as unknown as {
          timeout: (ms: number) => {
            emitWithAck: (event: string, payload: unknown) => Promise<Ack>;
          };
        };
        const ack = await untyped.timeout(ACK_TIMEOUT_MS).emitWithAck(event as string, payload);
        return ack ?? { ok: false, code: 'no_ack' };
      } catch {
        return { ok: false, code: 'timeout', message: 'The server did not respond.' };
      }
    },
    [],
  );

  const value = useMemo(
    () => ({ socket: socketRef.current, state, epoch, emit }),
    [state, epoch, emit],
  );

  return <SocketContext.Provider value={value}>{children}</SocketContext.Provider>;
}

export function useSocket(): SocketContextValue {
  const context = useContext(SocketContext);
  if (!context) throw new Error('useSocket must be used inside SocketProvider.');
  return context;
}

/** Subscribe to a server event for the lifetime of the component. */
export function useSocketEvent<E extends keyof ServerEvents>(
  event: E,
  handler: (payload: ServerEvents[E]) => void,
): void {
  const { socket } = useSocket();
  const saved = useRef(handler);
  saved.current = handler;

  useEffect(() => {
    if (!socket) return;
    const listener = (payload: ServerEvents[E]) => saved.current(payload);
    const untyped = socket as unknown as {
      on: (event: string, fn: (payload: unknown) => void) => void;
      off: (event: string, fn: (payload: unknown) => void) => void;
    };
    untyped.on(event as string, listener as (payload: unknown) => void);
    return () => {
      untyped.off(event as string, listener as (payload: unknown) => void);
    };
  }, [socket, event]);
}
