import { redirect } from 'next/navigation';

/** `/chat` was the route before Chats became one section of four. */
export default function ChatRedirect() {
  redirect('/chats');
}
