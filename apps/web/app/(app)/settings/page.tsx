'use client';

/**
 * Settings.
 *
 * Deliberately thin. Everything that is genuinely configurable today —
 * display name, language, the names people call you — already lives on the
 * profile page and is already wired to the API. Duplicating those controls
 * here would be two screens writing the same fields, which is how they end
 * up disagreeing.
 *
 * So this points at profile and holds the settings that have nowhere else
 * to go as they arrive. Spoken announcements are the first of them: they
 * belong to no other screen, and they are the first preference in this
 * product any client has ever surfaced.
 */

import Link from 'next/link';

import { Empty, SectionPage } from '@/components/nav/section-page';
import { AnnouncementSettings } from '@/components/settings/announcements';

export default function SettingsPage() {
  return (
    <SectionPage title="Settings">
      <AnnouncementSettings />
      <Empty
        title="Your details live on your profile"
        hint="Display name, language and the other ways people say your name are all there. Notification preferences and recording languages will appear here as they are built."
        action={
          <Link href="/profile" className="text-sm font-medium text-accent hover:underline">
            Open your profile →
          </Link>
        }
      />
    </SectionPage>
  );
}
