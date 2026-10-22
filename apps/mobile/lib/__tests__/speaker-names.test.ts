/**
 * What goes above a turn in the transcript.
 *
 * These three functions mirror `services/api/toktok/core/speakers.py`, which
 * is a duplication worth testing rather than apologising for: the server
 * decides who owns a task and the client decides what the page reads, and if
 * they disagree about what `Speaker 2` means then the transcript credits one
 * person while the task goes to another. The same cases are pinned on both
 * sides on purpose.
 */
import { canonicalLabel, speakerName, speakersIn, type Speaker } from '../speakers';

const named = (name: string, isMe = false): Speaker => ({ name, is_me: isMe });

describe('what counts as a label', () => {
  it('lands every spelling a model produces on one', () => {
    // The map is keyed on one spelling. A model is consistent about the word
    // and not about the spacing.
    expect(canonicalLabel('Speaker 1')).toBe('Speaker 1');
    expect(canonicalLabel('speaker 2')).toBe('Speaker 2');
    expect(canonicalLabel('SPEAKER  3')).toBe('Speaker 3');
    expect(canonicalLabel('Speaker 02')).toBe('Speaker 2');
  });

  it('does not mistake a name for a label', () => {
    for (const said of ['Hari', '', null, undefined, 'the team', 'Speaker one']) {
      expect(canonicalLabel(said)).toBeNull();
    }
  });
});

describe('the voices to offer', () => {
  it('lists them in the order they first speak', () => {
    // Not numeric order: the first voice in a conversation is the one
    // somebody is most likely to be naming, so it goes first on screen.
    const segments = [
      { start: '00:00', speaker: 'Speaker 2', text: 'you first' },
      { start: '00:04', speaker: 'Speaker 1', text: 'no, you' },
      { start: '00:08', speaker: 'Speaker 2', text: 'fine' },
    ];
    expect(speakersIn(segments)).toEqual(['Speaker 2', 'Speaker 1']);
  });

  it('does not offer a line the parser could not read', () => {
    // Those carry an empty speaker, and most of a one-person recording is
    // made of them. Offering one would put a blank row in the sheet.
    const segments = [
      { start: '', speaker: '', text: 'prose with no speaker' },
      { start: '00:02', speaker: 'Speaker 1', text: 'a turn' },
    ];
    expect(speakersIn(segments)).toEqual(['Speaker 1']);
  });

  it('offers nothing for a recording with no transcript', () => {
    expect(speakersIn(undefined)).toEqual([]);
    expect(speakersIn([])).toEqual([]);
  });
});

describe('what the transcript reads', () => {
  const speakers = { 'Speaker 1': named('Dinesh', true), 'Speaker 2': named('Hari Prasad') };

  it('shows the name once somebody has said it', () => {
    expect(speakerName('Speaker 2', speakers)).toBe('Hari Prasad');
  });

  it('matches however the segment spelled the label', () => {
    // The segment carries whatever the model wrote; the map is canonical.
    // Looking up the raw spelling is how this silently shows "speaker  1".
    expect(speakerName('speaker  1', speakers)).toBe('Dinesh');
  });

  it('falls back to the label, never to nothing', () => {
    // The label is the truth when nobody has said who was speaking. A blank
    // line above a turn is unreadable in a different way.
    expect(speakerName('Speaker 3', speakers)).toBe('Speaker 3');
    expect(speakerName('Speaker 1', undefined)).toBe('Speaker 1');
    expect(speakerName('Speaker 1', {})).toBe('Speaker 1');
  });

  it('shows the label for a person with no name', () => {
    // `user_id` alone attributes a task and is not something a reader can
    // see. Printing an id above a turn would be worse than the label.
    expect(speakerName('Speaker 1', { 'Speaker 1': { user_id: 'usr_a', is_me: true } })).toBe(
      'Speaker 1',
    );
  });

  it('resolves a label the extraction used as a name', () => {
    // This is what the action-item caption calls. `who` is free text and is
    // very often "Speaker 2", which is the whole reason the caption read as
    // a placeholder before.
    expect(speakerName('Speaker 2', speakers)).toBe('Hari Prasad');
    // And a real name is left exactly as the transcript said it: the map is
    // keyed on labels, so there is nothing here to match it against.
    expect(speakerName('Mohan', speakers)).toBe('Mohan');
  });
});
