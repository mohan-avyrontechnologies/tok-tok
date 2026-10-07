/**
 * The two things the obligation rows work out for themselves.
 *
 * Everything else about these views is the server's: which bucket a row
 * belongs in, what order they come in, what word a state is. That split is
 * deliberate and these tests are written to hold it — if a future change
 * starts deriving buckets on the phone, the `VIEWS` test below is what
 * notices that the vocabulary has drifted from the web app's.
 *
 * `partyLabel` looks trivial and is the one piece of real logic here: a row
 * that says "Bhavana" without saying which way round the obligation runs is
 * actively misleading, and getting it backwards would tell somebody they owe
 * work they are in fact waiting for.
 */

import { deadlineLabel, partyLabel, type ViewItem } from '../obligations';
import { VIEWS } from '../obligation-views';

function item(overrides: Partial<ViewItem> = {}): ViewItem {
  return {
    id: '01JOBLIGATION',
    source: 'obligation',
    title: 'send the deck',
    state: 'waiting_for_response',
    state_label: 'Waiting for reply',
    deadline_at: null,
    other_party_id: null,
    other_party_name: null,
    role: 'mine',
    kind: 'assignment',
    source_kind: 'message',
    source_ref: '01JMESSAGE',
    conversation_id: null,
    ...overrides,
  } as ViewItem;
}

describe('the four views', () => {
  it('is four, in the order the screen reads them', () => {
    expect(VIEWS.map((view) => view.key)).toEqual(['today', 'mine', 'theirs', 'done']);
  });

  it('says what would fill each one when it is empty', () => {
    // The old Follow-ups and Promises categories said "that part is still
    // being built" long after it was built. An empty state that describes
    // what belongs there cannot go stale the same way.
    for (const view of VIEWS) {
      expect(view.empty.length).toBeGreaterThan(0);
      expect(view.empty).not.toMatch(/still being built/i);
    }
  });
});

describe('naming the other person', () => {
  it('says who asked, when the work is mine', () => {
    expect(partyLabel(item({ role: 'mine', other_party_name: 'Abhilash' }))).toBe(
      'Abhilash asked',
    );
  });

  it('says who is being waited on, when the work is theirs', () => {
    expect(partyLabel(item({ role: 'theirs', other_party_name: 'Bhavana' }))).toBe(
      'waiting on Bhavana',
    );
  });

  it('says nothing at all for a reminder you set yourself', () => {
    // There is no other party, and inventing one would be worse than the
    // blank — "you asked" is not a thing anybody needs told.
    expect(partyLabel(item({ source: 'reminder', role: 'self' }))).toBeNull();
  });
});

describe('reading a deadline', () => {
  const NOW = new Date('2026-10-02T09:00:00Z').getTime();

  beforeEach(() => {
    jest.useFakeTimers().setSystemTime(NOW);
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('is honest about having no date', () => {
    // Not a blank cell: an obligation with no deadline is usually one
    // nobody has answered yet, which is a fact about it.
    expect(deadlineLabel(null)).toBe('No date');
    expect(deadlineLabel(undefined)).toBe('No date');
  });

  it('does not pretend an unparseable date is now', () => {
    expect(deadlineLabel('not a date at all')).toBe('No date');
  });

  it('counts in minutes inside the hour', () => {
    expect(deadlineLabel('2026-10-02T09:20:00Z')).toBe('in 20 min');
    expect(deadlineLabel('2026-10-02T08:40:00Z')).toBe('20 min ago');
  });

  it('counts in hours inside the day', () => {
    expect(deadlineLabel('2026-10-02T13:00:00Z')).toBe('in 4h');
    expect(deadlineLabel('2026-10-02T05:00:00Z')).toBe('4h ago');
  });

  it('calls the present moment Now', () => {
    expect(deadlineLabel('2026-10-02T09:00:00Z')).toBe('Now');
  });

  it('switches to an absolute time beyond a day', () => {
    // "in 73h" is not something anybody plans against.
    const label = deadlineLabel('2026-10-05T11:00:00Z');
    expect(label).not.toMatch(/in \d+h/);
    expect(label).not.toBe('No date');
  });
});
