/**
 * A shared location, inside a message.
 *
 * Fetched by message id rather than carried in the message payload. A thread
 * of two hundred messages would otherwise fetch two hundred shares it is not
 * going to draw, and a live one would be stale the moment it moved — so the
 * bubble asks for its own, once, and then listens.
 *
 * ## Listening is the whole point
 *
 * A live share that only updates when the thread is reopened is a pin with
 * extra steps. `location:updated` moves the marker in place; `location:ended`
 * is separate because the map has to stop expecting more — a share that
 * merely goes quiet is indistinguishable from one that broke, and that
 * difference is the reason somebody is watching.
 */
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';

import { ShareMap, type MapPoint } from '@/components/location/share-map';
import { api } from '@/lib/api';
import { stop as stopSharing } from '@/lib/location/share-service';
import { useSocketEvent } from '@/lib/socket';
import { useTheme, type as typeScale } from '@/lib/theme';

interface Loaded {
  shareId: string;
  live: boolean;
  kind: 'pin' | 'live';
  endsAt: Date | null;
  endReason: string | null;
  points: MapPoint[];
}

export function LocationBubble({
  messageId,
  mine,
}: {
  messageId: string;
  /** Only the person sharing gets a stop control. */
  mine: boolean;
}) {
  const theme = useTheme();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const { data, error } = await api.GET('/v1/location/messages/{message_id}/share', {
        params: { path: { message_id: messageId } },
      });
      if (cancelled) return;
      if (error || !data) {
        setFailed(true);
        return;
      }
      setLoaded({
        shareId: data.share.id,
        live: data.share.is_live,
        kind: data.share.kind,
        endsAt: data.share.expires_at ? new Date(data.share.expires_at) : null,
        endReason: data.share.end_reason ?? null,
        points: data.points.map((p) => ({ latitude: p.latitude, longitude: p.longitude })),
      });
    })();
    return () => {
      cancelled = true;
    };
  }, [messageId]);

  useSocketEvent(
    'location:updated',
    useCallback(
      (payload) => {
        if (payload.message_id !== messageId) return;
        setLoaded((current) =>
          current === null
            ? current
            : {
                ...current,
                // Appended rather than replacing the list: the trail is the
                // path so far, and a map that only ever knows the latest
                // point cannot draw where somebody has been.
                points: [
                  ...current.points,
                  { latitude: payload.latitude, longitude: payload.longitude },
                ],
              },
        );
      },
      [messageId],
    ),
  );

  useSocketEvent(
    'location:ended',
    useCallback(
      (payload) => {
        if (payload.message_id !== messageId) return;
        setLoaded((current) =>
          current === null ? current : { ...current, live: false, endReason: payload.reason },
        );
      },
      [messageId],
    ),
  );

  if (failed) {
    return (
      <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
        This location is no longer available.
      </Text>
    );
  }

  if (loaded === null) {
    return (
      <View
        style={{
          height: 180,
          borderRadius: theme.radius.sm,
          backgroundColor: theme.color.surfaceRaised,
        }}
      />
    );
  }

  const latest = loaded.points.length > 0 ? loaded.points[loaded.points.length - 1]! : null;

  return (
    <View style={{ gap: theme.space[1] }}>
      <ShareMap
        latest={latest}
        trail={loaded.kind === 'live' ? loaded.points : undefined}
        live={loaded.live}
        endsAt={loaded.endsAt}
        onStop={
          mine && loaded.live
            ? () => {
                // Optimistic: the map stops saying "live" immediately, and
                // the server hears next. A stop that waited for the network
                // would leave the button looking broken on a slow
                // connection, which is when somebody most wants it to work.
                setLoaded((current) =>
                  current === null ? current : { ...current, live: false, endReason: 'stopped' },
                );
                void stopSharing('stopped');
              }
            : undefined
        }
      />

      {/* Said only once it is over, and only for the two endings that are
          not self-evident from the map going still. */}
      {!loaded.live && loaded.kind === 'live' && (
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          {loaded.endReason === 'expired' ? 'Live sharing ended' : 'Sharing stopped'}
        </Text>
      )}
    </View>
  );
}
