"""What a message is about, and whether it is worth saying out loud.

Three decisions live here, kept together because they are the same decision
seen from different distances: what kind of message this is, whether that
kind is worth interrupting somebody for, and — in a group — whether it was
meant for them at all.

Pure. No database, no provider, no clock. The model supplies a category and
a list of people it thinks were addressed; everything after that is rules,
and rules are the part that has to be inspectable. "Why did my phone say
that out loud" should be answerable by reading one file.

## Why the categories are a closed set

An open-ended label is unusable downstream. The spoken line is a
pre-recorded clip chosen by category, the per-person setting is a list of
categories, and the chat label is a word with a colour — all three need the
set to be finite and known at build time. A model allowed to invent
"follow-up-ish" produces a notification with no clip, no setting and no
label.

Eight, and the last two are the ones that matter. `personal` and `other`
exist so the model has somewhere to put a birthday wish and a shrug, rather
than rounding them to the nearest work category because the schema offered
nothing else. Most chat is one of those two, and most chat should be silent.
"""

from __future__ import annotations

import re
from typing import Any

#: Every category the classifier may return.
#:
#: Ordered roughly by how much a person would want to be interrupted, which
#: is also the order they are offered in the settings screen.
CATEGORIES: tuple[str, ...] = (
    "urgent",
    "meeting",
    "deadline",
    "approval",
    "payment",
    "task",
    "personal",
    "other",
)

#: The categories an announcement may be made for.
#:
#: Work-relevant and non-personal, which is the whole rule. `personal` is
#: excluded because a phone announcing "you got a personal message" in a
#: shared office is worse than silence, and `other` because it is what the
#: model picks when nothing fits — announcing on it would mean announcing on
#: everything the model was unsure about.
ANNOUNCING: frozenset[str] = frozenset(
    {"urgent", "meeting", "deadline", "approval", "payment", "task"}
)

#: What each category is called on screen and in the spoken line.
#:
#: Deliberately a noun that reads naturally after "you got a ... message":
#: "you got a meeting message" rather than "you got a MEETING message".
LABELS: dict[str, str] = {
    "urgent": "urgent",
    "meeting": "meeting",
    "deadline": "deadline",
    "approval": "approval",
    "payment": "payment",
    "task": "task",
    "personal": "personal",
    "other": "other",
}

#: The structured shape the classifier must return.
#:
#: Two fields, and the second is the part that is easy to miss. In a group,
#: announcing to everybody turns nine phones into nine interruptions for a
#: message meant for one person — so the same call that decides *what* the
#: message is also decides *who* it was aimed at, because it is the only
#: thing in the system that can read "Uday, can you join at 3?" and know
#: that is a message for Uday.
CLASSIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "category": {
            "type": "string",
            "enum": list(CATEGORIES),
            "description": (
                "What this message is about. Use 'personal' for anything "
                "social — greetings, birthdays, meals, chat between friends "
                "— and 'other' when none of the work categories genuinely "
                "fit. Those two are the common answers."
            ),
        },
        "addressed": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The names of the people this message is aimed at, copied "
                "exactly from the member list you were given. Empty when it "
                "is addressed to the group as a whole rather than to anyone "
                "in particular. A message that merely mentions somebody in "
                "passing is not addressed to them."
            ),
        },
    },
    "required": ["category", "addressed"],
}

CLASSIFY_SYSTEM = (
    "You label one chat message, for a product that reads the label out "
    "loud on somebody's phone.\n\n"
    "That is the whole context you need to judge by: a wrong work label "
    "makes a phone announce a birthday wish as a deadline, and a wrong "
    "'personal' label leaves a payment approval silent. When a message "
    "could be read either way, prefer 'personal' or 'other' — a missed "
    "announcement is a message somebody reads a few minutes later, and a "
    "false one is an interruption they did not need.\n\n"
    "Judge the message as written. Do not infer urgency from a sender's "
    "role, do not treat a polite 'as soon as possible' as 'urgent', and do "
    "not promote a casual suggestion to a meeting. 'Urgent' means the "
    "message itself says something is wrong or cannot wait.\n\n"
    "For `addressed`, name only people the message is actually aimed at — "
    "by @mention, by name in the vocative, or by an unmistakable second "
    "person reference to one member. 'Has anyone seen the file?' is "
    "addressed to nobody in particular. 'Uday, can you send it?' is "
    "addressed to Uday. Copy names exactly as they appear in the member "
    "list; a name you invent matches nobody and silences the message."
)


#: The longest a message can be and still be dismissed without a model.
#:
#: Chit-chat is short. Anything past this gets looked at properly, because
#: the cost of being wrong is asymmetric: a wasted call costs a fraction of
#: a cent, and a work message wrongly skipped is never announced and never
#: labelled — the row caches the decision, so nothing retries it.
#:
#: Forty is generous for "ok thanks, see you tomorrow" and short of almost
#: anything carrying an instruction.
CHIT_CHAT_MAX_CHARS = 40

#: Messages that are the whole message, and mean nothing to a work day.
#:
#: Matched against the entire text after normalising, never as a substring.
#: "ok" is chit-chat; "ok, send the invoice by 5" is not, and a substring
#: rule would skip both. That is the single most important property here.
#:
#: Three languages, because a Hindi "ठीक है" is exactly as uninteresting as
#: an English "ok" and a gate that only knew English would send every
#: Hindi acknowledgement to a model.
_CHIT_CHAT = frozenset(
    {
        # English: acknowledgement
        "ok",
        "okay",
        "okk",
        "k",
        "kk",
        "yes",
        "yeah",
        "yep",
        "yup",
        "ya",
        "no",
        "nope",
        "nah",
        "sure",
        "fine",
        "cool",
        "nice",
        "great",
        "good",
        "perfect",
        "done",
        "noted",
        "got it",
        "gotcha",
        "sounds good",
        "will do",
        "np",
        "no problem",
        "welcome",
        "you're welcome",
        "thanks",
        "thank you",
        "thanks a lot",
        "thx",
        "tysm",
        "ty",
        "cheers",
        # English: greeting and farewell
        "hi",
        "hii",
        "hello",
        "hey",
        "heya",
        "yo",
        "good morning",
        "good afternoon",
        "good evening",
        "good night",
        "gm",
        "gn",
        "bye",
        "byee",
        "goodbye",
        "see you",
        "see ya",
        "cya",
        "take care",
        # English: noise
        "lol",
        "lmao",
        "haha",
        "hahaha",
        "hehe",
        "hmm",
        "hmmm",
        "oh",
        "ohh",
        "ah",
        "wow",
        "same",
        "ikr",
        "brb",
        "omg",
        # Hindi
        "haan",
        "han",
        "nahi",
        "theek hai",
        "thik hai",
        "ok hai",
        "accha",
        "acha",
        "shukriya",
        "dhanyavaad",
        "namaste",
        "हाँ",
        "हां",
        "नहीं",
        "ठीक",
        "ठीक है",
        "अच्छा",
        "धन्यवाद",
        "शुक्रिया",
        "नमस्ते",
        "सुप्रभात",
        # Telugu
        "avunu",
        "kadu",
        "sare",
        "dhanyavadalu",
        "namaskaram",
        "అవును",
        "కాదు",
        "సరే",
        "సరే సరే",
        "ధన్యవాదాలు",
        "నమస్కారం",
        "మంచిది",
    }
)

#: Characters that carry meaning: letters in any script, and digits.
#:
#: Used to decide whether a message is *only* emoji and punctuation. `\w`
#: with the Unicode flag covers Latin, Devanagari and Telugu alike, which
#: is the point — a rule built on ASCII would call every Telugu message
#: meaningless.
_MEANINGFUL = re.compile(r"[^\W_]", re.UNICODE)

#: Trailing noise to strip before matching: punctuation, emoji, whitespace.
#:
#: "ok!!" , "thanks 🙏" and "ok..." are the same message as "ok", and a set
#: that had to list every decorated spelling would never be complete.
_DECORATION = re.compile(r"[\s!?.,;:~\-_*'\"()\[\]" + "\U0001f000-\U0001faff☀-➿️‍" + r"]+")


def obviously_chit_chat(body: str) -> bool:
    """Whether this message can be dismissed without asking a model.

    The cheap gate in front of the classifier, and deliberately a timid
    one. Its job is not to decide what a message means — that is the
    model's — but to recognise the handful of messages that cannot
    possibly mean anything to a work day, so the model is not paid to read
    "ok".

    Three ways in, and all three require the *whole* message to qualify:

    - nothing but emoji, punctuation or whitespace;
    - short, and exactly one of the known acknowledgements or greetings;
    - short, and that same phrase repeated or decorated — "ok ok", "hiii",
      "thanks!! 🙏".

    Substring matching is deliberately absent and is the most important
    thing about this function. "ok" is chit-chat; "ok, send the invoice by
    5" is an instruction, and a rule looking for "ok" anywhere would skip
    both. Everything here anchors on the entire text.

    The asymmetry decides every judgement call. A message wrongly let
    through costs one short model call. A message wrongly skipped is never
    classified, never labelled and never announced — and because the row
    caches the outcome, nothing ever reconsiders it. So anything that
    could conceivably carry an instruction goes to the model.
    """
    text = body.strip()
    if not text:
        return True
    if len(text) > CHIT_CHAT_MAX_CHARS:
        # Long enough to say something. Not worth guessing about.
        return False

    # Nothing but emoji, punctuation and spaces. A thumbs up is an answer,
    # not a message.
    if not _MEANINGFUL.search(text):
        return True

    stripped = _DECORATION.sub(" ", text).strip().casefold()
    if not stripped:
        return True
    if stripped in _CHIT_CHAT:
        return True

    # "ok ok", "yes yes yes" — the same word, said twice for emphasis.
    words = stripped.split()
    if len(words) > 1 and len(set(words)) == 1 and words[0] in _CHIT_CHAT:
        return True

    # Two acknowledgements run together: "ok thanks", "yes sure". Only when
    # *every* part is itself chit-chat, so "ok send it" is not caught by the
    # "ok" at the front — which is the property the whole gate turns on.
    return 1 < len(words) <= 4 and all(word in _CHIT_CHAT for word in words)


def normalise_category(value: object) -> str:
    """The model's answer, reduced to one of ours.

    Anything unrecognised becomes `other`, which is the silent option. A
    category that fell through is a category nobody chose deliberately, and
    the cautious reading of "I do not know what this is" is not to announce
    it — the alternative is a phone speaking because a model returned a
    typo.
    """
    text = str(value or "").strip().lower()
    return text if text in CATEGORIES else "other"


def announces(category: str, *, enabled: bool, chosen: frozenset[str] | set[str] | None) -> bool:
    """Whether this category should interrupt this person.

    Three gates, in widening order of who set them.

    `enabled` is the person's own switch and wins over everything. `chosen`
    is the subset of categories they kept — `None` means they have not
    chosen, which is treated as "all of the announcing ones" rather than as
    "none", because a new setting that silently turns a feature off is a
    feature nobody discovers. And `ANNOUNCING` is the product's own line:
    `personal` and `other` are never announced however the setting is
    arranged, because a list that let somebody opt into hearing "you got a
    personal message" would be offering them a mistake.
    """
    if not enabled:
        return False
    if category not in ANNOUNCING:
        return False
    if chosen is None:
        return True
    return category in chosen


def addressed_in_group(
    *,
    addressed: list[str],
    member_names: dict[str, str],
    exclude: str | None = None,
) -> set[str]:
    """Which members a group message was aimed at, as user ids.

    The model answers in names because that is what it was shown; this turns
    them back into ids, and drops anything that does not match a real member
    — a hallucinated name silences a message rather than waking a stranger.

    Matching is case-folded and trimmed. A display name is typed by a person
    and the model copies it back through a JSON round trip; insisting on
    byte equality would mean "uday" failing to match "Uday" and the
    announcement going nowhere, which is a silent failure and the worst kind
    here.
    """
    by_name = {name.strip().casefold(): user_id for user_id, name in member_names.items() if name}
    found: set[str] = set()
    for raw in addressed:
        user_id = by_name.get(str(raw).strip().casefold())
        if user_id is not None and user_id != exclude:
            found.add(user_id)
    return found


#: The announcement, per language, with the category word for each.
#:
#: On the server rather than in the clients' catalogues, because this line is
#: the *title of a push notification* — it is composed before any client is
#: involved, and the phone it lands on may have been asleep for hours. The
#: clients have their own copies of the category words for the chat label;
#: this is the one that has to exist at send time.
#:
#: Three languages, the same three `core.languages` defines. A tag that is
#: not one of them falls back to English rather than failing: an
#: announcement in the wrong language is still an announcement, and a
#: KeyError here would lose the notification entirely.
_LINES: dict[str, dict[str, str]] = {
    "en-IN": {
        # The article lives in the word, not the template. "you got a
        # approval message" is what a {what} slot produces, and it is the
        # kind of wrong that survives review and then appears on a lock
        # screen — a rule picking "a" or "an" from the first letter would
        # also work and would be one more thing to get right per language.
        "_": "Hey {name}, you got {what} message",
        # The same line with the sender in it, used whenever we know who
        # sent. A separate template rather than a suffix on the one above,
        # because "from X" does not go on the end in either of the other two
        # languages — Hindi and Telugu both put the sender before the noun.
        "_from": "Hey {name}, you got {what} message from {sender}",
        # And both again for somebody whose display name we do not have. Whole
        # sentences rather than a stand-in word dropped into the two above,
        # because the address is not a word in every language — see the
        # Telugu entry, which has no address at all.
        "_anon": "Hey there, you got {what} message",
        "_anon_from": "Hey there, you got {what} message from {sender}",
        "urgent": "an urgent",
        "meeting": "a meeting",
        "deadline": "a deadline",
        "approval": "an approval",
        "payment": "a payment",
        "task": "a task",
    },
    "hi-IN": {
        "_": "{name}, आपको एक {what} मैसेज आया है",
        "_from": "{name}, आपको {sender} से एक {what} मैसेज आया है",
        "_anon": "नमस्ते, आपको एक {what} मैसेज आया है",
        "_anon_from": "नमस्ते, आपको {sender} से एक {what} मैसेज आया है",
        "urgent": "ज़रूरी",
        "meeting": "मीटिंग",
        "deadline": "डेडलाइन",
        "approval": "अनुमोदन",
        "payment": "पेमेंट",
        "task": "काम",
    },
    "te-IN": {
        "_": "{name} గారు, మీకు ఒక {what} సందేశం వచ్చింది",
        "_from": "{name} గారు, మీకు {sender} నుండి ఒక {what} సందేశం వచ్చింది",
        # No address, deliberately. Telugu's honorific is a suffix — `గారు`
        # follows the name — so there is nowhere to put a greeting in its
        # place: substituting one produced "హలో గారు", which is "hello sir"
        # and reads as a bug rather than a politeness. The sentence without
        # an address is both natural and neutral, so it simply opens with
        # what happened.
        "_anon": "మీకు ఒక {what} సందేశం వచ్చింది",
        "_anon_from": "మీకు {sender} నుండి ఒక {what} సందేశం వచ్చింది",
        "urgent": "అత్యవసర",
        "meeting": "మీటింగ్",
        "deadline": "గడువు",
        "approval": "ఆమోదం",
        "payment": "చెల్లింపు",
        "task": "పని",
    },
}

# There is no table of stand-in names here any more, and that is the point.
#
# It used to be one word per language — "there", "नमस्ते", "హలో" — dropped into
# the `{name}` slot when a profile had no display name. That works wherever
# the address is a prefix and fails where it is not: Telugu's `గారు` is an
# honorific *suffix*, so the substitution produced "హలో గారు, మీకు ..." —
# "hello sir", which reads as a bug rather than a politeness.
#
# So the four combinations of (name or not) x (sender or not) are four whole
# sentences per language, and a language that addresses nobody when it has no
# name is free to say so.


def announcement_line(
    *, name: str | None, category: str, language: str | None, sender: str | None = None
) -> str:
    """The sentence a phone shows, and reads out loud.

    Built here rather than on the device because it is the title of a push
    notification: it has to exist before the message leaves the server, for
    a phone that may be asleep. The device's only job is to speak it.

    ``sender`` is who it came from, and naming them is most of what makes
    this worth hearing: "you got a meeting message" tells somebody to go and
    look, "you got a meeting message from Akshay" often tells them whether
    they need to. Omitted when we do not have it, rather than filled with a
    placeholder — "a message from Someone" is worse than not saying.

    Falls back to English for an unknown language, and to a sentence that
    addresses nobody for a missing name. Both are deliberate — this is the
    last step before a notification goes out, and the failure mode of raising
    here is no notification at all, which is strictly worse than one in the
    wrong language.
    """
    catalogue = _LINES.get(language or "", _LINES["en-IN"])
    what = catalogue.get(category)
    if what is None:
        # A category with no word in this language. The English entry
        # carries its own article, so this stays grammatical; a bare key
        # would not, and would read as a leaked enum.
        what = _LINES["en-IN"].get(category, category)

    who = (name or "").strip()
    whom = (sender or "").strip()
    key = f"{'' if who else '_anon'}{'_from' if whom else ''}" or "_"
    # A catalogue missing the key it was sent for falls back to the nearest
    # thing it has rather than raising, for the same reason the language
    # fallback exists — and via the with-sender line first, because dropping
    # the sender is the more visible of the two losses. `.format` ignores
    # arguments a template has no slot for, so neither step has to know
    # which ones those are.
    template = catalogue.get(key) or catalogue.get("_from" if whom else "_") or catalogue["_"]
    return template.format(name=who, what=what, sender=whom)


#: How much of a task gets read aloud.
#:
#: A task is somebody's own sentence and can be a paragraph. Two hundred
#: characters is about fifteen seconds of speech, which is already at the
#: limit of what somebody listens to from a pocket — and the notification
#: beside it carries the whole thing for anybody who wants the rest.
SPOKEN_TASK_LIMIT = 200


#: What a task or a reminder is read out as, per language.
#:
#: Separate from `_LINES` above, which is about a *message* arriving — "you
#: got a meeting message". A task is not an arrival: nothing has just come in,
#: something is now due. "You got a task message" would be wrong in a way
#: that sounds like a bug.
#:
#: Each one names the kind before the words, because the words are somebody's
#: own phrasing and can be anything: "bring groceries", "ఒక థమ్స్ అప్
#: తీసుకోరావాలి". Without the prefix a phone simply says a fragment out loud
#: and the person has to work out why.
_SPOKEN_ALERTS: dict[str, dict[str, str]] = {
    "en-IN": {
        "task": "You have a task: {what}",
        "reminder": "Reminder: {what}",
        # Somebody else has not done the thing you asked for. Addressed to the
        # person waiting, which is the one case where the sentence is about
        # another person's work.
        "waiting": "{who} has not replied about: {what}",
        # The same person, told about a deadline rather than a silence.
        # "{who} has not replied about: send the deck" is wrong about both of
        # these: the first has nothing to reply to, and the second is about
        # work that is late rather than an answer that never came.
        "waiting_due": "{who} has this due soon: {what}",
        "waiting_late": "{who} has not done this yet: {what}",
        # For all three, when there is no name to use.
        "waiting_anon": "Still waiting on: {what}",
        # And the one piece of good news on this side of a promise. An
        # assistant that says "no reply from Hari yet" every fifteen minutes
        # and nothing at all when he replies only ever brings bad news.
        "done_by": "{who} has done it: {what}",
        "done_anon": "This is done: {what}",
        # A task firing because of where the phone is. The place comes first
        # because it is the reason, and hearing the reason is what lets
        # somebody notice a fence that fired in the wrong street.
        "at_place": "You're near {where}: {what}",
    },
    "hi-IN": {
        "task": "आपके लिए एक काम है: {what}",
        "reminder": "याद दिलाना: {what}",
        "waiting": "{who} ने अब तक जवाब नहीं दिया: {what}",
        "waiting_due": "{who} को यह जल्दी करना है: {what}",
        "waiting_late": "{who} ने यह अब तक नहीं किया: {what}",
        "waiting_anon": "अब तक जवाब नहीं आया: {what}",
        "done_by": "{who} ने यह कर दिया: {what}",
        "done_anon": "यह हो गया: {what}",
        "at_place": "आप {where} के पास हैं: {what}",
    },
    "te-IN": {
        "task": "మీకు ఒక పని ఉంది: {what}",
        "reminder": "గుర్తు చేస్తున్నాను: {what}",
        "waiting": "{who} ఇంకా సమాధానం ఇవ్వలేదు: {what}",
        "waiting_due": "{who} ఇది త్వరలో చేయాలి: {what}",
        "waiting_late": "{who} ఇంకా ఇది చేయలేదు: {what}",
        "waiting_anon": "ఇంకా సమాధానం రాలేదు: {what}",
        "done_by": "{who} ఇది పూర్తి చేశారు: {what}",
        "done_anon": "ఇది పూర్తయింది: {what}",
        "at_place": "మీరు {where} దగ్గర ఉన్నారు: {what}",
    },
}


def spoken_alert_line(
    *,
    what: str,
    kind: str = "task",
    language: str | None = None,
    who: str | None = None,
    where: str | None = None,
) -> str:
    """The sentence a phone reads out for a task or a reminder.

    `where` is the place a crossing fired at, when one did. It changes the
    whole sentence rather than being appended: "You're near Home: meet
    friend" leads with the reason, which is what lets somebody notice a fence
    that fired in the wrong street. `kind` is ignored when it is given — a
    task is a task, and why it went off now is the more useful half.

    Built on the server for the same reason the message line is: it has to
    exist before the push leaves, for a phone that may be asleep and whose
    only job is to say it.

    `what` is the person's own words and is never edited — a task says what
    somebody said, and tidying it is how a quote becomes a paraphrase. It is
    trimmed and capped, because the whole string is read aloud and a
    paragraph-long task is a phone talking for a minute.

    Falls back to English for an unknown language and to the task kind for an
    unknown kind. Both deliberate: this is the last step before a notification
    goes out, and raising here means no notification at all, which is strictly
    worse than one in the wrong language.
    """
    catalogue = _SPOKEN_ALERTS.get(language or "", _SPOKEN_ALERTS["en-IN"])
    words = " ".join((what or "").split())[:SPOKEN_TASK_LIMIT].strip()
    if not words:
        # Nothing to say. The caller decides what to do about it; speaking
        # "You have a task:" and stopping is worse than saying nothing.
        return ""

    name = (who or "").strip()
    somewhere = (where or "").strip()
    if kind == "done_by":
        key = "done_by" if name else "done_anon"
    elif kind.startswith("waiting"):
        # Three sentences for the person who is owed something — no reply, a
        # deadline coming, a deadline gone — and one fallback for all three
        # when there is no name to put in them. A line that says "has not
        # replied" with nobody named reads as a bug.
        key = kind if name else "waiting_anon"
    elif somewhere:
        # A task firing because of where the phone is says so. The place is
        # the *reason*, and a spoken line that gave only the task would tell
        # a different story from the notification beside it — which is worse
        # than either alone, because the two disagreeing is what makes
        # somebody distrust both.
        key = "at_place"
    else:
        key = kind
    template = catalogue.get(key) or catalogue.get("task") or _SPOKEN_ALERTS["en-IN"]["task"]
    return template.format(what=words, who=name, where=somewhere)


def clip_name(*, category: str, language: str | None) -> str:
    """The bundled audio clip for this category, in this language.

    A notification that arrives while the app is closed cannot run code to
    speak, so the sound is a file the app already has — one per category per
    language, generated once. This is the name both sides agree on: the
    server puts it in the payload, the phone looks it up among its assets.

    Deliberately a flat name rather than a path. The web resolves it to a
    URL and Android to a raw resource, and neither can use the other's
    spelling.
    """
    tag = (language or "en-IN").replace("-", "_").lower()
    return f"announce_{category}_{tag}"


#: The same announcement without a name in it, for the bundled clips.
#:
#: A clip is recorded before any message exists, so it can say neither who
#: it is for nor who it is from. That is what the closed-app path gives up,
#: and it is stated here rather than left implicit in a script: a phone with
#: the app shut says "You got a meeting message", and a phone with it open
#: says "Hey Uday, you got a meeting message from Akshay".
_CLIP_LINES: dict[str, str] = {
    "en-IN": "You got {what} message",
    "hi-IN": "आपको एक {what} मैसेज आया है",
    "te-IN": "మీకు ఒక {what} సందేశం వచ్చింది",
}


def clip_line(*, category: str, language: str | None) -> str:
    """What to synthesise for this category's clip, in this language."""
    catalogue = _LINES.get(language or "", _LINES["en-IN"])
    what = catalogue.get(category) or _LINES["en-IN"].get(category, category)
    template = _CLIP_LINES.get(language or "", _CLIP_LINES["en-IN"])
    return template.format(what=what)
