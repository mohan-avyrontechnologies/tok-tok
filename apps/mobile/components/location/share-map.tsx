/**
 * The map inside a message bubble.
 *
 * MapLibre with OpenFreeMap tiles: no API key, no billing account, no
 * per-view cost, and no third party receiving a position. That last part is
 * the one that matters for the data-safety declaration — a tile request asks
 * for a square of the world roughly a city block across, which the map view
 * works out for itself. We never send a coordinate anywhere but our own
 * server.
 *
 * ## Why the pin and the live share are one component
 *
 * They differ in exactly two ways: a live one has a trail behind it and a
 * countdown above it. Making them separate components would mean two map
 * configurations, two camera behaviours and two sets of tile handling to keep
 * in step, for a difference a caller can express in a prop.
 *
 * ## What it deliberately does not do
 *
 * It does not follow the marker. A map that recentres itself every twenty
 * seconds cannot be panned — the moment somebody drags to look at the street
 * the share is heading towards, the next fix snatches it back. The camera is
 * jumped once when the first position arrives and then left alone.
 */
import { useEffect, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import {
  Camera,
  GeoJSONSource,
  Layer,
  Map,
  Marker,
  type CameraRef,
} from '@maplibre/maplibre-react-native';

import { useTheme, type as typeScale } from '@/lib/theme';

/**
 * OpenFreeMap's hosted style. Free, no key, no published usage cap.
 *
 * Named here rather than inlined at the call site because if it ever has to
 * change — a different host, a self-hosted style — this is the one line.
 */
export const MAP_STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';

export interface MapPoint {
  latitude: number;
  longitude: number;
}

export function ShareMap({
  latest,
  trail,
  live,
  endsAt,
  onStop,
  height = 180,
}: {
  latest: MapPoint | null;
  /** The path so far, oldest first. Empty or absent for a pin. */
  trail?: readonly MapPoint[];
  live: boolean;
  /** When a live share runs out, for the line above the map. */
  endsAt?: Date | null;
  /** Shown only to the person sharing. */
  onStop?: () => void;
  height?: number;
}) {
  const theme = useTheme();
  const camera = useRef<CameraRef>(null);
  const [centred, setCentred] = useState(false);

  // Once, when the first position arrives, and never again. See the note
  // above about why this is not a follow.
  useEffect(() => {
    if (centred || latest === null) return;
    camera.current?.jumpTo({ center: [latest.longitude, latest.latitude], zoom: 15 });
    setCentred(true);
  }, [latest, centred]);

  if (latest === null) {
    // A share whose first point has not arrived yet. Says so rather than
    // showing an empty map of the Atlantic, which is where a map with no
    // centre lands.
    return (
      <View
        style={{
          height,
          borderRadius: theme.radius.sm,
          backgroundColor: theme.color.surfaceRaised,
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        <Text style={[typeScale.caption, { color: theme.color.inkSoft }]}>
          Waiting for a location…
        </Text>
      </View>
    );
  }

  const path = trail && trail.length > 1 ? trail : null;

  return (
    <View style={{ gap: theme.space[2] }}>
      <View style={{ height, borderRadius: theme.radius.sm, overflow: 'hidden' }}>
        <Map
          style={{ flex: 1 }}
          mapStyle={MAP_STYLE_URL}
          // OpenFreeMap's attribution is carried by the style itself, which
          // is where it belongs and where a bubble cannot crop it off. The
          // compass is noise at this size.
          compass={false}
        >
          <Camera ref={camera} />

          {path && (
            <GeoJSONSource
              id="trail"
              data={{
                type: 'Feature',
                properties: {},
                geometry: {
                  type: 'LineString',
                  coordinates: path.map((p) => [p.longitude, p.latitude]),
                },
              }}
            >
              <Layer
                id="trail-line"
                source="trail"
                type="line"
                layout={{ 'line-cap': 'round', 'line-join': 'round' }}
                paint={{
                  'line-color': theme.color.accent,
                  'line-width': 3,
                  'line-opacity': 0.65,
                }}
              />
            </GeoJSONSource>
          )}

          <Marker id="here" lngLat={[latest.longitude, latest.latitude]}>
            {/* Drawn rather than imaged, like every other glyph in this app
                — there is no icon set here. A white ring around the dot so
                it stays visible over both pale streets and dark parkland. */}
            <View
              style={{
                width: 20,
                height: 20,
                borderRadius: 10,
                borderWidth: 3,
                borderColor: '#FFFFFF',
                backgroundColor: live ? theme.color.accent : theme.color.ink,
              }}
            />
          </Marker>
        </Map>
      </View>

      {live && (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: theme.space[3] }}>
          <Text style={[typeScale.caption, { color: theme.color.accent, flex: 1 }]}>
            {endsAt ? `Sharing live until ${timeOf(endsAt)}` : 'Sharing live'}
          </Text>
          {onStop && (
            // Deliberately a plain pressable rather than the app's Button:
            // this sits inside a message bubble, and a full-width button
            // there reads as the message rather than as a control on it.
            <Pressable onPress={onStop} hitSlop={8} accessibilityRole="button">
              <Text style={[typeScale.caption, { color: theme.color.danger }]}>Stop</Text>
            </Pressable>
          )}
        </View>
      )}
    </View>
  );
}

function timeOf(date: Date): string {
  try {
    return date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  } catch {
    // A locale the engine does not have. The map above already says it is
    // live; losing the time is not worth an empty bubble.
    return '';
  }
}
