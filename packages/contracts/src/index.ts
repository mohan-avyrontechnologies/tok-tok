/**
 * The socket contract, generated from the Pydantic models in
 * `services/api/toktok/realtime/events.py`.
 *
 * Import event names from here rather than typing the string literal, so a
 * rename on the server becomes a compile error in every client.
 */
export * from './generated/events';

/**
 * Rules both clients must agree with the server about. Not generated — the
 * server states these as Pydantic constraints rather than in the OpenAPI
 * shape a generator could read — so they are mirrored here by hand and
 * tested against the numbers in `auth/schemas.py`.
 */
export * from './credentials';
