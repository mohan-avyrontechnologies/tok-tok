'use client';

/**
 * What happened while you were away.
 *
 * Reminders that fired, messages that arrived, promises coming due. The
 * events all exist — the reminder sweep emits them, push delivers them —
 * but nothing stores them as a readable history, so there is no list to
 * show yet.
 *
 * The shell exists because the rail links here and a link that goes
 * nowhere is worse than a page that explains itself.
 */

import { Empty, SectionPage } from '@/components/nav/section-page';

export default function NotificationsPage() {
  return (
    <SectionPage title="Notifications" subtitle="Reminders, messages and follow-ups.">
      <Empty
        title="Nothing to show yet"
        hint="Reminders and messages are delivered to your devices today, but they are not kept as a history you can scroll. That history is part of the assistant work."
      />
    </SectionPage>
  );
}
