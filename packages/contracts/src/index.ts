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

/**
 * Naming a photograph taken in the app, so the server recognises it as one.
 * The suffix decides whether it reaches the vision model at all.
 */
export * from './capture';

/**
 * Redrawing a stored question-and-answer the way a live one is drawn, so
 * the two platforms cannot disagree about a reloaded history.
 */
export * from './asking';

/**
 * What a message was classified as, for the label in the thread. Mirrors
 * `core/announcements.py`; the server decides, this draws it.
 */
export * from './categories';
export * from './languages';

/**
 * Bounding a write so a request that has died stops pretending. Nothing in
 * this product set a timeout on anything, and a reminder is where that
 * cost somebody a notification.
 */
export * from './timeouts';
