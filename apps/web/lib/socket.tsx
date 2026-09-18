'use client';

import type { ClientEvents, ServerEvents } from '@toktok/contracts';
import { io, type Socket } from 'socket.io-client';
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

import { useAuth } from './auth';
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

const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? 'http://localhost:8000';
const ACK_TIMEOUT_MS = 10_000;

export function SocketProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const [state, setState] = useState<ConnectionState>('connecting');
  const [epoch, setEpoch] = useState(0);
  const socketRef = useRef<TypedSocket | null>(null);

  useEffect(() => {
    if (status !== 'authenticated') {
      socketRef.current?.disconnect();
      socketRef.current = null;
      setState('offline');
      return;
    }

    const socket: TypedSocket = io(WS_URL, {
      path: '/ws/socket.io',
      transports: ['websocket', 'polling'],
      // Read the token fresh on every attempt. A reconnect after the access
      // token rotated must not present the expired one it was created with.
      auth: (cb) => cb({ token: getAccessToken() }),
      reconnection: true,
      reconnectionDelay: 500,
      reconnectionDelayMax: 5_000,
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
    return () => {
      socket.removeAllListeners();
      socket.disconnect();
      socketRef.current = null;
    };
  }, [status]);

  const emit = useCallback(
    async <E extends keyof ClientEvents>(event: E, payload: ClientEvents[E]): Promise<Ack> => {
      const socket = socketRef.current;
      if (!socket?.connected) {
        return { ok: false, code: 'offline', message: 'Not connected.' };
      }
      try {
        // timeout() so a lost ack surfaces as a failure the composer can
        // retry, rather than a message stuck pending forever.
        const untyped = socket as unknown as {
          timeout: (ms: number) => { emitWithAck: (event: string, payload: unknown) => Promise<Ack> };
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
