'use client';

/**
 * Personal Notes.
 *
 * The reminder panel already existed and already worked — it was a slide-over
 * inside the chat page, which made the assistant's memory of your commitments
 * a thing you opened *while doing something else*. It is a section now, and
 * the panel itself is unchanged: this page gives it a place to live rather
 * than replacing it.
 *
 * `onClose` navigates back to Chats. The panel was written to be dismissed,
 * and a section has nothing to dismiss to — so the closest honest meaning is
 * "take me back to where I was".
 */

import { useRouter } from 'next/navigation';

import { ReminderPanel } from '@/components/reminders/reminder-panel';

export default function NotesPage() {
  const router = useRouter();

  return (
    <div className="mx-auto w-full max-w-5xl px-5 py-8 md:px-8">
      <ReminderPanel onClose={() => router.push('/chats')} />
    </div>
  );
}
