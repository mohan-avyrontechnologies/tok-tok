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
 * positioned once, declaratively, and then left alone.
 *
 * ## Why declaratively, and not by moving it afterwards
 *
 * It used to mount the camera with no position at all and then call `jumpTo`
 * from an effect. An effect runs after the first paint and after the native
 * view is attached — so the jump either arrived late or, if the map was not
 * ready to receive it, never arrived. The first frame was therefore the
 * camera's default: longitude zero, latitude zero, zoom zero. A shared
 * location rendered as the whole planet, with the pin somewhere in the Gulf
 * of Guinea, and it stayed that way.
 *
 * `initialViewState` is read by the map as it is created, so the first frame
 * is already correct and there is nothing to arrive late. It is also only
 * read once, which is exactly the "do not follow" behaviour above — the same
 * property the effect was providing by accident.
 */
import { Linking, Pressable, Text, View } from 'react-native';
import { Camera, GeoJSONSource, Layer, Map, Marker } from '@maplibre/maplibre-react-native';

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

/**
 * Open a position in the phone's maps app.
 *
 * A `geo:` URI rather than a maps.google.com link, which is the difference
 * between the app opening at that point and a browser opening a page that
 * then asks to open the app. Android resolves it to whatever is installed —
 * Google Maps on nearly every handset, and something else where it is not,
 * which is the right behaviour for a link that means "show me this place".
 *
 * The coordinate is repeated as `q` on purpose. `geo:lat,lng` alone centres
 * the map and drops no pin on some versions, so the point somebody tapped is
 * left for them to find; `q` is what marks it.
 */
export async function openInMaps(point: MapPoint, label?: string): Promise<void> {
  const at = `${point.latitude},${point.longitude}`;
  const query = label ? `${at}(${encodeURIComponent(label)})` : at;
  try {
    await Linking.openURL(`geo:${at}?q=${query}`);
  } catch {
    // No maps app, or an OEM that refuses the scheme. Nothing is broken by
    // failing here — the map in the bubble is still on screen — and there is
    // no second guess worth making.
  }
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
          // A tap opens the position in whatever maps app the phone has.
          //
          // Before this, a tap did nothing useful: the only thing on the map
          // that handled one was the attribution button, so tapping a shared
          // location opened a dialog about map data. The information somebody
          // wants from a 180-pixel map is "where is that, and how do I get
          // there", and neither answer is in this bubble — they are both one
          // tap away in an app built for them.
          //
          // The attribution button keeps its own tap, because it is a child
          // view and gets the event first. That matters: the licence requires
          // the attribution to be reachable, so this deliberately does not
          // cover the map with a transparent pressable.
          onPress={() => void openInMaps(latest)}
        >
          {/* Positioned as the map is built, so the first frame is right.
              `latest` is non-null by here — the early return above covers a
              share whose first point has not arrived — so there is never a
              frame without a centre to use. */}
          <Camera
            initialViewState={{
              center: [latest.longitude, latest.latitude],
              // Close enough to read the street, wide enough to see which
              // way the road goes. A pin at zoom 18 is a texture.
              zoom: 15,
            }}
          />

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
