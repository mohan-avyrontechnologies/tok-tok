/**
 * A task about somebody else, and the two buttons that answer it.
 *
 * The product creates everything it hears without asking, with one exception:
 * a task heard about *another person* does not go live on their list. It
 * reaches them as "From Sharath's recording: send the deck" with Accept and
 * "Not mine" on it, and chases nobody until they answer.
 *
 * That exception was not there for one deploy, and what shipped in its place
 * is the one failure in this product that costs somebody who never chose to
 * use it: a colleague nagged every fifteen minutes about a task they had not
 * agreed to, out of a meeting they did not record.
 *
 * So two things are tested here. The words, because Accept cannot be answered
 * without them — "is this mine?" needs "who said so?". And the wiring, by
 * reading the source, because Accept and "Not mine" are a consent decision
 * and a button pointed at its neighbour records the opposite of what somebody
 * tapped.
 */
import { cameFrom, waitingOn } from '../task-provenance';

describe('where a task came from', () => {
  it('names the person and the recording', () => {
    expect(cameFrom({ other_party_name: 'Sharath', asked_by_text: null, source_kind: 'recording' })).toBe(
      "From Sharath's recording",
    );
  });

  it('names a message as a message', () => {
    expect(cameFrom({ other_party_name: 'Hari', asked_by_text: null, source_kind: 'message' })).toBe(
      "From Hari's message",
    );
  });

  it('falls back to the name the transcript used', () => {
    // "Asked by Amma" with no account to point at. The server keeps this for
    // exactly this case — see `ViewItem.asked_by_text`.
    expect(cameFrom({ other_party_name: null, asked_by_text: 'Amma', source_kind: 'recording' })).toBe(
      "From Amma's recording",
    );
  });

  it('prefers the account over the transcript', () => {
    expect(
      cameFrom({ other_party_name: 'Sharath', asked_by_text: 'Speaker 2', source_kind: 'recording' }),
    ).toBe("From Sharath's recording");
  });

  it('drops the source when it is one with no good word', () => {
    // `ledger` is a source kind. "From Hari's ledger" is not a sentence
    // anybody would write, so the name alone is the better answer.
    expect(cameFrom({ other_party_name: 'Hari', asked_by_text: null, source_kind: 'ledger' })).toBe(
      'From Hari',
    );
  });

  it('still says something when it knows nobody', () => {
    // Never blank. An empty line where the provenance should be reads as a
    // rendering bug and says nothing about the decision in front of you.
    expect(cameFrom({ other_party_name: null, asked_by_text: null, source_kind: null })).toBe(
      'Waiting for you to accept',
    );
  });

  it('treats whitespace as nothing', () => {
    expect(cameFrom({ other_party_name: '  ', asked_by_text: null, source_kind: 'recording' })).toBe(
      'Waiting for you to accept',
    );
  });
});

describe('the same row, from the other side', () => {
  it('says who has not answered', () => {
    // "I told Rahul" and "Rahul agreed" are different facts, and only one of
    // them means the work is going to happen.
    expect(waitingOn({ other_party_name: 'Rahul' })).toBe('Waiting for Rahul to accept');
  });

  it('says it is unanswered even with no name', () => {
    expect(waitingOn({ other_party_name: null })).toBe('Waiting to be accepted');
  });
});

describe('what the row offers while it is unanswered', () => {
  /**
   * Source-level, because what is asserted is which buttons exist in which
   * branch — and the risk is a button that sends the wrong verb, which no
   * amount of rendering would make obvious.
   */
  const { readFileSync } = require('node:fs') as typeof import('node:fs');
  const { join } = require('node:path') as typeof import('node:path');
  const root = join(__dirname, '..', '..');

  const row = readFileSync(join(root, 'components', 'obligations', 'obligation-list.tsx'), 'utf-8');
  const lib = readFileSync(join(root, 'lib', 'obligations.ts'), 'utf-8');

  it('offers Accept and "Not mine"', () => {
    expect(row).toContain('label="Accept"');
    expect(row).toContain('label="Not mine"');
  });

  it('sends them to the two endpoints that check who is asking', () => {
    // `/accept` and `/decline` go through `_owned_by` on the server, so only
    // the person who owes the task can answer. `/confirm` admits either
    // party, which would let the person who created it agree on their
    // behalf — a record of consent that never happened.
    expect(row).toContain("onAct('accept')");
    expect(row).toContain("onAct('decline')");
    expect(lib).toContain("accept: () => api.POST('/v1/obligations/{obligation_id}/accept'");
    expect(lib).toContain("decline: () => api.POST('/v1/obligations/{obligation_id}/decline'");
  });

  it('wires every action to an endpoint by name, not by position', () => {
    // A `Record` over the action union: adding an action without wiring it
    // is a type error rather than a silent fall-through to the last branch
    // of a ternary, which used to be `snooze`.
    expect(lib).toContain('const calls: Record<ObligationAction, ');
  });

  it('withholds the verbs that assume somebody already agreed', () => {
    /**
     * Done, Snooze, "Not a task" and the place picker are answers to a
     * different question. The server refuses most of them in this state —
     * snooze would otherwise *write* a schedule onto a task nobody accepted
     * — and offering nine buttons where the honest number is two is how a
     * question stops looking like one.
     *
     * Read as the contents of that branch rather than as text order, which
     * is what this did: it asserted each label appeared *after*
     * `mineToAnswer ? (` in the file, and broke the moment a third branch
     * was added above it for "which Hari?" — for a behaviour that had not
     * changed at all.
     */
    const opens = row.indexOf('mineToAnswer ? (');
    expect(opens).toBeGreaterThan(-1);
    const branch = row.slice(opens, row.indexOf(') : (', opens));

    expect(branch).toContain('label="Accept"');
    expect(branch).toContain('label="Not mine"');
    for (const withheld of [
      'label="Done"',
      'label="Snooze"',
      'label="Not a task"',
      'label="Change place"',
      'label="Cancel"',
    ]) {
      expect(branch).not.toContain(withheld);
    }
  });

  it('asks which one before asking whether it is yours', () => {
    /**
     * Three things a `suggested` row can be, and the order matters. A row
     * that does not know *whose* task it is cannot sensibly ask that person
     * to accept it — so "which Hari?" is checked first, and the accept
     * branch is explicitly gated on it not applying.
     *
     * Without that gate both questions render on the same row.
     */
    expect(row).toContain('unsettled ? (');
    expect(row).toContain('const unsettled = unanswered && item.for_text != null;');
    expect(row).toContain('const mineToAnswer = unanswered && !unsettled');
  });

  it('does not say "Added:" about a task it did not add to your list', () => {
    // The "Added: … · tap to change / undo" line is the product owning up to
    // something it did. Nothing was added to the assignee's list by the
    // assignee, and the undo is not theirs either.
    expect(row).toContain('{item.auto && !finished && !unanswered && (');
  });
});

describe('the importance picker', () => {
  const { readFileSync } = require('node:fs') as typeof import('node:fs');
  const { join } = require('node:path') as typeof import('node:path');
  const root = join(__dirname, '..', '..');
  const row = readFileSync(join(root, 'components', 'obligations', 'obligation-list.tsx'), 'utf-8');

  it('is on the row, which is now the only place it can be', () => {
    // It lived on the confirmation card and nowhere else, so deleting the
    // card made the model's reading of "medical" final.
    expect(row).toContain('Importance: ');
    expect(row).toContain('flow.setImportance(item, option)');
  });

  it('shows what each one does rather than what it is called', () => {
    // From `lib/task-importance`, so this screen and the server's behaviour
    // cannot drift apart silently. They already did once, over quiet hours.
    expect(row).toContain('IMPORTANCE_EFFECTS[option]');
  });
});
