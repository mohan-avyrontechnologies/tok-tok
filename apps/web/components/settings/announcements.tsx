'use client';

/**
 * Turning spoken announcements on, and choosing what they cover.
 *
 * Two controls because they answer two different questions. The switch is
 * "do I want this at all"; the list is "which kinds are worth interrupting
 * me for". Collapsing them into six switches would mean somebody turning
 * the feature off has to turn six things off and remember what they were
 * to turn it back on.
 *
 * ## The one that is easy to get wrong
 *
 * "Has not chosen" and "chose none" are different states and the server
 * stores them differently — null and `[]`. Null means all of them, which is
 * what a new account gets; `[]` means somebody deliberately silenced every
 * category and must hear nothing. So this screen shows null as *all ticked*
 * rather than as none, and the first time somebody unticks one it sends the
 * remaining five rather than a single removal.
 */

import { useState } from 'react';

import { ANNOUNCING, categoryLabel, type Category } from '@toktok/contracts';

import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useI18n } from '@/lib/i18n';

export function AnnouncementSettings() {
  const { user, updateUser } = useAuth();
  const { language } = useI18n();

  const [enabled, setEnabled] = useState(user?.announce_enabled ?? true);
  // Null from the server means "has not chosen", which is all of them.
  const [chosen, setChosen] = useState<Set<Category>>(
    () => new Set((user?.announce_categories as Category[] | null) ?? ANNOUNCING),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  function toggle(category: Category) {
    setSaved(false);
    setChosen((current) => {
      const next = new Set(current);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const categories = ANNOUNCING.filter((category) => chosen.has(category));
      const { data, error: failure } = await api.PATCH('/v1/users/me', {
        body: {
          announce_enabled: enabled,
          // Always a list, never null. Null is the server's word for "never
          // chosen", and once somebody has opened this screen and pressed
          // save they have chosen — including when they chose none.
          announce_categories: categories,
        },
      });
      if (failure || !data) {
        setError(errorMessage(failure, 'That could not be saved.'));
        return;
      }
      updateUser({
        announce_enabled: data.announce_enabled,
        announce_categories: data.announce_categories,
      });
      setSaved(true);
    } catch {
      setError('Could not reach Tok-Tok.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="flex flex-col gap-4 rounded-xl border border-rule bg-surface p-5">
      <div className="flex flex-col gap-1">
        <h2 className="text-[16px] font-semibold text-ink">Spoken announcements</h2>
        <p className="text-[13.5px] text-ink-mid">
          Work messages are read out by name — “Hey {user?.display_name ?? 'there'}, you got a
          meeting message”. Personal messages are never announced.
        </p>
      </div>

      <label className="flex items-center gap-2.5">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => {
            setEnabled(event.target.checked);
            setSaved(false);
          }}
          className="h-4 w-4 accent-accent"
        />
        <span className="text-[14px] text-ink">Announce work messages</span>
      </label>

      <fieldset
        // Dimmed rather than removed when the switch is off: somebody
        // turning it back on should find their choices where they left
        // them, not an empty panel they have to fill in again.
        disabled={!enabled}
        className={`flex flex-col gap-2 ${enabled ? '' : 'pointer-events-none opacity-50'}`}
      >
        <legend className="mb-1 text-[13px] font-medium text-ink">Announce these</legend>
        {ANNOUNCING.map((category) => (
          <label key={category} className="flex items-center gap-2.5">
            <input
              type="checkbox"
              checked={chosen.has(category)}
              onChange={() => toggle(category)}
              className="h-4 w-4 accent-accent"
            />
            <span className="text-[14px] text-ink-mid">{categoryLabel(category, language)}</span>
          </label>
        ))}
      </fieldset>

      {enabled && chosen.size === 0 && (
        // Said plainly rather than prevented. Turning every category off is
        // a legitimate way to silence announcements while leaving the
        // switch on, and a screen that quietly refused to save it would be
        // worse than one that says what it will do.
        <p className="text-[12.5px] text-ink-soft">
          Nothing is ticked, so nothing will be announced.
        </p>
      )}

      {error && (
        <p role="alert" className="text-[13px] text-danger">
          {error}
        </p>
      )}

      <div className="flex items-center gap-3">
        <Button onClick={() => void save()} loading={saving} className="self-start">
          {saving ? 'Saving' : 'Save'}
        </Button>
        {saved && <span className="text-[13px] text-ink-soft">Saved</span>}
      </div>

      <p className="text-[12.5px] text-ink-soft">
        On a phone, announcements use the notification sound, so Do Not Disturb and your
        notification volume apply. With Tok-Tok open, the message is spoken with your name in it.
      </p>
    </section>
  );
}
