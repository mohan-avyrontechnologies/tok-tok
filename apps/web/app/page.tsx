import { redirect } from 'next/navigation';

/**
 * The front door opens onto Chats.
 *
 * Not a dashboard: one would be mostly empty until there are enough notes
 * and recordings to summarise, and an empty dashboard is a worse first
 * impression than the thing people actually came to use.
 */
export default function Home() {
  redirect('/chats');
}
