'use client';

/**
 * Whether this account is on the obligation views yet.
 *
 * `null` while the answer is unknown, which callers must treat as "draw
 * neither" rather than "off". Defaulting to off would render the old screen
 * for a frame and then replace it, and a screen that rearranges itself after
 * load reads as a bug rather than as a rollout.
 *
 * Read from `/v1/users/me` rather than the session payload: the flag is a
 * fact about the rollout, and `to_summary` on the server has no settings to
 * compute it from. One request on a screen that already makes one.
 */

import { useEffect, useState } from 'react';

import { api } from '@/lib/api';

export function useObligationsUi(): boolean | null {
  const [enabled, setEnabled] = useState<boolean | null>(null);

  useEffect(() => {
    let alive = true;
    void (async () => {
      const { data } = await api.GET('/v1/users/me');
      // A failed request leaves the old screen in place. The views are the
      // new thing; falling back to what already worked is the safe way to
      // be wrong here.
      if (alive) setEnabled(Boolean(data?.obligations_ui));
    })();
    return () => {
      alive = false;
    };
  }, []);

  return enabled;
}
