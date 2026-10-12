"use client";

import { createContext, useContext, useMemo, type ReactNode } from "react";

import { useAuth } from "./auth";

/**
 * Interface strings, in the reader's language.
 *
 * A flat catalogue per language rather than nested namespaces: the app is not
 * large enough for the indirection to pay, and a flat key is greppable — you
 * can find every use of a string by searching for its key.
 *
 * `system-messages.ts` stays separate on purpose. Those entries are
 * *functions* over event data ("X added Y and Z"), not constants, and forcing
 * both shapes into one catalogue would make the common case worse to serve
 * the rare one. Both read the same language.
 */

export const FALLBACK_LANGUAGE = "en-IN";

const EN = {
  "chat.title": "Chats",
  "chat.startByEmail": "Start a chat by email",
  "chat.start": "Start",
  "chat.newGroup": "New group",
  "chat.sendByVoice": "Send by voice",
  "chat.noConversations": "No conversations yet",
  "chat.noConversationsHint":
    "Enter someone's email above to start talking to them.",
  "chat.pickOne": "Pick a conversation",
  "chat.pickOneHint":
    "Or start a new one with someone's email address. Speak to send a message to whoever you name.",
  "chat.noMessages": "No messages yet",
  "chat.messagePlaceholder": "Message",
  "chat.send": "Send",
  "chat.members": "Members",
  "chat.memberCount": "{count} members",
  "chat.deleted": "This message was deleted",
  "chat.signedInAs": "Signed in as {name}",
  "chat.profile": "Profile",
  "chat.live": "Live",
  "chat.reconnecting": "Reconnecting",
  "chat.offline": "Offline",

  "message.translate": "Translate",
  "message.translating": "Translating",
  "message.showOriginal": "Show original",
  "message.showTranslation": "Show translation",
  "message.listen": "Listen",
  "message.alreadyInYourLanguage": "Already in your language",
  "message.speechUnavailable": "Reading aloud is not available yet",

  "profile.title": "Your profile",
  "profile.displayName": "Display name",
  "profile.status": "Status",
  "profile.language": "Language",
  "profile.languageHint":
    "Messages, voice notes, recordings and document summaries all come back in this language. People still see what you wrote in yours.",
  "profile.nameVariants": "Other ways people say your name",
  "profile.nameVariantsHint":
    "Comma separated. Voice routing checks these too, so a name said differently still reaches you.",
  "profile.save": "Save changes",
  "profile.saving": "Saving",
  "profile.saved": "Saved.",
  "profile.signOut": "Sign out",

  // --- voice routing (P7) --------------------------------------------------
  // The panel these belong to is the one a Hindi or Telugu speaker is most
  // likely to be standing in, so English-only was the worst place to leave
  // a gap.
  "voice.title.idle": "Send by voice",
  "voice.title.recording": "Listening",
  "voice.title.transcribing": "Making out the words",
  "voice.title.review": "What you said",
  "voice.title.analysing": "Working out who this is for",
  "voice.title.deciding": "Who this goes to",
  "voice.title.sending": "Sending",
  "voice.title.sent": "Sent",
  "voice.close": "Close",
  "voice.deliveredTo": "Delivered to",
  "voice.undo": "Undo ({count})",
  "voice.transcribingLabel": "Making out the words…",
  "voice.transcribingDetail": "Your recording is being read.",
  "voice.analysingLabel": "Working out who this is for…",
  "voice.analysingDetail": "Matching the names you said against your contacts.",
  "voice.whatYouSaid": "What you said",
  "voice.transcriptPlaceholder":
    "Standup moved to ten. Send this to Abhilash and Uday.",
  "voice.transcriptLabel": "Transcript",
  "voice.hintStub":
    "Speech recognition is not configured yet, so type what you said — the rest of the routing works.",
  "voice.hintHeard":
    "Correct it if it was misheard — the message sends in your words, not ours.",
  "voice.hintTyped": "Say who it is for, the way you would out loud.",
  "voice.analyse": "Work out who this is for",
  "voice.sayItAgain": "Say it again",
  "voice.theMessage": "The message",
  "voice.noRecipient":
    "No recipient was named. Say who it is for — “send this to Abhilash” — or close this and type the message instead.",
  "voice.cancel": "Cancel",
  "voice.send": "Send",
  "voice.sending": "Sending",
  "voice.done": "Done",
  "voice.micPrompt": "Hold a thought and say who it is for",
  "voice.micExample":
    "“Standup moved to ten — send this to Abhilash and Uday.” Speak in English, Hindi or Telugu.",
  "voice.typeInstead": "Type it instead",
  "voice.startRecording": "Start recording",
  "voice.stopRecording": "Stop recording",
  "voice.recordingStatus": "Recording, {time}",
  "voice.heard": "heard",
  "voice.noMatch": "Nobody in your contacts matches that name.",
  "voice.pickInstead": "Nothing matched that name. Pick who you meant:",
  "voice.chooseFirst": "Choose who this is for.",
  "voice.errorStart": "Could not start recording.",
  "voice.errorSave": "That recording could not be saved.",
  "voice.errorTranscribe": "Those words could not be made out.",
  "voice.errorRoute": "Could not work out who that was for.",
  "voice.errorSend": "That message did not send.",
  "voice.errorChoose": "Choose who this is for.",
  "voice.recipient": "Recipient",
  "voice.recipients": "Recipients",
  "voice.errorHeardNothing":
    "That did not catch anything. Try again, a little closer to the microphone.",

  // --- reminders ---
  // English-only on screen, like voice routing and for the same reason: the
  // title shown on the confirmation card is the text that gets saved, so the
  // chrome around it must not read as a translation of something else.
  "reminders.title": "Reminders",
  "reminders.open": "Reminders",
  "reminders.new": "New reminder",
  "reminders.placeholder": "Remind me tomorrow at 10 AM to call Abhilash",
  "reminders.inputLabel": "What should I remind you about?",
  "reminders.speak": "Say it instead",
  "reminders.listening": "Listening",
  "reminders.hearing": "Making out the words",
  "reminders.understanding": "Working out when",
  "reminders.understand": "Continue",
  "reminders.heading": "Reminder",
  "reminders.set": "Set Reminder",
  "reminders.cancel": "Cancel",
  "reminders.saving": "Setting…",
  "reminders.overdue": "Overdue",
  "reminders.today": "Today",
  "reminders.upcoming": "Upcoming",
  "reminders.none": "No reminders yet.",
  "reminders.noneToday": "Nothing left today.",
  "reminders.noneUpcoming": "Nothing coming up.",
  "reminders.done": "Done",
  "reminders.snooze": "Snooze",
  "reminders.snooze10": "Snooze 10 min",
  "reminders.delete": "Cancel reminder",
  "reminders.pause": "Pause",
  "reminders.resume": "Resume",
  "reminders.paused": "Paused",
  "reminders.edit": "Edit",
  "reminders.save": "Save",
  "reminders.repeats": "Repeats",
  "reminders.snoozed": "Snoozed",
  "reminders.whichOne": "Which one did you mean?",
  "reminders.ambiguous": "More than one reminder matches that. Choose one.",
  "reminders.dueNow": "Reminder",
  "reminders.errorParse": "Could not work out what to remind you about.",
  "reminders.errorSave": "That reminder could not be set.",
  // Distinct from errorSave on purpose: a refusal is known, a timeout is
  // not. Nobody can say whether the reminder was saved, and claiming it
  // failed could be a lie that costs somebody the reminder twice.
  "reminders.errorSlow":
    "Tok-Tok is taking too long to answer. Your reminder may not have been saved — check your reminders before setting it again.",
  "reminders.errorLoad": "Could not load your reminders.",
  "reminders.nothingMatched": "No reminder matches that.",
} as const;

export type MessageKey = keyof typeof EN;
type Catalogue = Record<MessageKey, string>;

const HI: Catalogue = {
  ...EN,
  "chat.title": "बातचीत",
  "chat.startByEmail": "ईमेल से बातचीत शुरू करें",
  "chat.start": "शुरू करें",
  "chat.newGroup": "नया समूह",
  "chat.sendByVoice": "बोलकर भेजें",
  "chat.noConversations": "अभी कोई बातचीत नहीं",
  "chat.noConversationsHint": "बात शुरू करने के लिए ऊपर किसी का ईमेल लिखें।",
  "chat.pickOne": "कोई बातचीत चुनें",
  "chat.pickOneHint":
    "या ऊपर किसी का ईमेल लिखकर नई बातचीत शुरू करें। बोलकर भी भेज सकते हैं।",
  "chat.noMessages": "अभी कोई संदेश नहीं",
  "chat.messagePlaceholder": "संदेश",
  "chat.send": "भेजें",
  "chat.members": "सदस्य",
  "chat.memberCount": "{count} सदस्य",
  "chat.deleted": "यह संदेश हटा दिया गया",
  "chat.signedInAs": "{name} के रूप में साइन इन",
  "chat.profile": "प्रोफ़ाइल",
  "chat.live": "लाइव",
  "chat.reconnecting": "फिर से जुड़ रहे हैं",
  "chat.offline": "ऑफ़लाइन",
  "message.translate": "अनुवाद करें",
  "message.translating": "अनुवाद हो रहा है",
  "message.showOriginal": "मूल दिखाएं",
  "message.showTranslation": "अनुवाद दिखाएं",
  "message.listen": "सुनें",
  "message.alreadyInYourLanguage": "पहले से आपकी भाषा में",
  "message.speechUnavailable": "पढ़कर सुनाना अभी उपलब्ध नहीं है",
  "profile.title": "आपकी प्रोफ़ाइल",
  "profile.displayName": "नाम",
  "profile.status": "स्थिति",
  "profile.language": "भाषा",
  "profile.languageHint":
    "संदेश, आवाज़ नोट, रिकॉर्डिंग और दस्तावेज़ सारांश सब इसी भाषा में आएंगे। आपने जो लिखा वह दूसरों को उनकी भाषा में दिखेगा।",
  "profile.nameVariants": "आपका नाम और किन तरीकों से कहा जाता है",
  "profile.nameVariantsHint":
    "अल्पविराम से अलग करें। आवाज़ से भेजते समय ये भी देखे जाते हैं।",
  "profile.save": "सहेजें",
  "profile.saving": "सहेजा जा रहा है",
  "profile.saved": "सहेजा गया।",
  "profile.signOut": "साइन आउट",
  "voice.title.idle": "बोलकर भेजें",
  "voice.title.recording": "सुन रहे हैं",
  "voice.title.transcribing": "शब्द समझे जा रहे हैं",
  "voice.title.review": "आपने जो कहा",
  "voice.title.analysing": "यह किसके लिए है, पता कर रहे हैं",
  "voice.title.deciding": "यह किसे जाएगा",
  "voice.title.sending": "भेजा जा रहा है",
  "voice.title.sent": "भेज दिया",
  "voice.close": "बंद करें",
  "voice.deliveredTo": "भेजा गया",
  "voice.undo": "वापस लें ({count})",
  "voice.transcribingLabel": "शब्द समझे जा रहे हैं…",
  "voice.transcribingDetail": "आपकी रिकॉर्डिंग पढ़ी जा रही है।",
  "voice.analysingLabel": "यह किसके लिए है, पता कर रहे हैं…",
  "voice.analysingDetail":
    "आपने जो नाम कहे, उन्हें आपके संपर्कों से मिलाया जा रहा है।",
  "voice.whatYouSaid": "आपने जो कहा",
  "voice.transcriptPlaceholder": "कल मीटिंग है। अभिलाष को भेजो।",
  "voice.transcriptLabel": "प्रतिलेख",
  "voice.hintStub":
    "आवाज़ पहचान अभी चालू नहीं है, इसलिए आपने जो कहा वह लिख दें — बाकी सब वैसे ही काम करेगा।",
  "voice.hintHeard":
    "गलत सुना गया हो तो सुधार लें — संदेश आपके ही शब्दों में जाएगा।",
  "voice.hintTyped": "जैसे बोलकर कहते, वैसे ही लिखें कि यह किसके लिए है।",
  "voice.analyse": "पता करें यह किसके लिए है",
  "voice.sayItAgain": "फिर से बोलें",
  "voice.theMessage": "संदेश",
  "voice.noRecipient":
    "किसी का नाम नहीं आया। कहें कि यह किसके लिए है — “अभिलाष को भेजो” — या इसे बंद करके संदेश लिख दें।",
  "voice.cancel": "रद्द करें",
  "voice.send": "भेजें",
  "voice.sending": "भेजा जा रहा है",
  "voice.done": "हो गया",
  "voice.micPrompt": "कुछ सोचें और कहें कि यह किसके लिए है",
  "voice.micExample":
    "“कल मीटिंग है — अभिलाष और उदय को भेजो।” अंग्रेज़ी, हिंदी या तेलुगु में बोलें।",
  "voice.typeInstead": "इसके बजाय लिखें",
  "voice.startRecording": "रिकॉर्डिंग शुरू करें",
  "voice.stopRecording": "रिकॉर्डिंग रोकें",
  "voice.recordingStatus": "रिकॉर्डिंग, {time}",
  "voice.heard": "सुना",
  "voice.noMatch": "आपके संपर्कों में इस नाम का कोई नहीं है।",
  "voice.pickInstead": "इस नाम से कुछ नहीं मिला। चुनिए किसे भेजना है:",
  "voice.chooseFirst": "चुनिए यह किसके लिए है।",
  "voice.errorStart": "रिकॉर्डिंग शुरू नहीं हो सकी।",
  "voice.errorSave": "यह रिकॉर्डिंग सहेजी नहीं जा सकी।",
  "voice.errorTranscribe": "वे शब्द समझ नहीं आए।",
  "voice.errorRoute": "यह किसके लिए है, पता नहीं चल सका।",
  "voice.errorSend": "यह संदेश नहीं भेजा जा सका।",
  "voice.errorChoose": "चुनें कि यह किसके लिए है।",
  "voice.recipient": "पाने वाला",
  "voice.recipients": "पाने वाले",
  "voice.errorHeardNothing":
    "कुछ सुनाई नहीं दिया। माइक के थोड़ा पास से फिर कोशिश करें।",
};

const TE: Catalogue = {
  ...EN,
  "chat.title": "సంభాషణలు",
  "chat.startByEmail": "ఇమెయిల్‌తో సంభాషణ మొదలుపెట్టండి",
  "chat.start": "మొదలుపెట్టు",
  "chat.newGroup": "కొత్త సమూహం",
  "chat.sendByVoice": "మాట్లాడి పంపండి",
  "chat.noConversations": "ఇంకా సంభాషణలు లేవు",
  "chat.noConversationsHint": "మాట్లాడటం మొదలుపెట్టడానికి పైన ఇమెయిల్ ఇవ్వండి.",
  "chat.pickOne": "ఒక సంభాషణ ఎంచుకోండి",
  "chat.pickOneHint":
    "లేదా పైన ఇమెయిల్ ఇచ్చి కొత్త సంభాషణ మొదలుపెట్టండి. మాట్లాడి కూడా పంపవచ్చు.",
  "chat.noMessages": "ఇంకా సందేశాలు లేవు",
  "chat.messagePlaceholder": "సందేశం",
  "chat.send": "పంపు",
  "chat.members": "సభ్యులు",
  "chat.memberCount": "{count} సభ్యులు",
  "chat.deleted": "ఈ సందేశం తొలగించబడింది",
  "chat.signedInAs": "{name}గా సైన్ ఇన్ అయ్యారు",
  "chat.profile": "ప్రొఫైల్",
  "chat.live": "లైవ్",
  "chat.reconnecting": "మళ్లీ కలుపుతోంది",
  "chat.offline": "ఆఫ్‌లైన్",
  "message.translate": "అనువదించు",
  "message.translating": "అనువదిస్తోంది",
  "message.showOriginal": "అసలుది చూపించు",
  "message.showTranslation": "అనువాదం చూపించు",
  "message.listen": "వినండి",
  "message.alreadyInYourLanguage": "ఇప్పటికే మీ భాషలో ఉంది",
  "message.speechUnavailable": "చదివి వినిపించడం ఇంకా అందుబాటులో లేదు",
  "profile.title": "మీ ప్రొఫైల్",
  "profile.displayName": "పేరు",
  "profile.status": "స్థితి",
  "profile.language": "భాష",
  "profile.languageHint":
    "సందేశాలు, వాయిస్ నోట్లు, రికార్డింగ్‌లు, పత్రాల సారాంశాలు అన్నీ ఈ భాషలోనే వస్తాయి. మీరు రాసింది ఇతరులకు వారి భాషలో కనిపిస్తుంది.",
  "profile.nameVariants": "మీ పేరును ఇంకా ఎలా పిలుస్తారు",
  "profile.nameVariantsHint":
    "కామాతో వేరు చేయండి. వాయిస్ ద్వారా పంపేటప్పుడు ఇవి కూడా చూస్తాం.",
  "profile.save": "సేవ్ చేయి",
  "profile.saving": "సేవ్ అవుతోంది",
  "profile.saved": "సేవ్ అయ్యింది.",
  "profile.signOut": "సైన్ అవుట్",
  "voice.title.idle": "మాట్లాడి పంపండి",
  "voice.title.recording": "వింటున్నాం",
  "voice.title.transcribing": "మాటలు గుర్తిస్తున్నాం",
  "voice.title.review": "మీరు చెప్పింది",
  "voice.title.analysing": "ఇది ఎవరికో చూస్తున్నాం",
  "voice.title.deciding": "ఇది ఎవరికి వెళ్తుంది",
  "voice.title.sending": "పంపుతోంది",
  "voice.title.sent": "పంపాం",
  "voice.close": "మూసివేయి",
  "voice.deliveredTo": "పంపాం",
  "voice.undo": "వెనక్కి తీసుకో ({count})",
  "voice.transcribingLabel": "మాటలు గుర్తిస్తున్నాం…",
  "voice.transcribingDetail": "మీ రికార్డింగ్ చదువుతున్నాం.",
  "voice.analysingLabel": "ఇది ఎవరికో చూస్తున్నాం…",
  "voice.analysingDetail":
    "మీరు చెప్పిన పేర్లను మీ పరిచయాలతో సరిపోలుస్తున్నాం.",
  "voice.whatYouSaid": "మీరు చెప్పింది",
  "voice.transcriptPlaceholder": "రేపు మీటింగ్ ఉంది. రమేష్ కి పంపు.",
  "voice.transcriptLabel": "లిప్యంతరీకరణ",
  "voice.hintStub":
    "వాయిస్ గుర్తింపు ఇంకా అమర్చలేదు, అందుకే మీరు చెప్పింది టైప్ చేయండి — మిగతాదంతా పని చేస్తుంది.",
  "voice.hintHeard":
    "తప్పుగా విన్నట్టయితే సరిచేయండి — సందేశం మీ మాటల్లోనే వెళ్తుంది.",
  "voice.hintTyped": "నోటితో చెప్పినట్టే, ఇది ఎవరికో రాయండి.",
  "voice.analyse": "ఇది ఎవరికో చూడు",
  "voice.sayItAgain": "మళ్లీ చెప్పండి",
  "voice.theMessage": "సందేశం",
  "voice.noRecipient":
    "ఎవరి పేరూ రాలేదు. ఇది ఎవరికో చెప్పండి — “రమేష్ కి పంపు” — లేదా దీన్ని మూసి సందేశం టైప్ చేయండి.",
  "voice.cancel": "రద్దు చేయి",
  "voice.send": "పంపు",
  "voice.sending": "పంపుతోంది",
  "voice.done": "అయ్యింది",
  "voice.micPrompt": "ఒక ఆలోచన చెప్పి, అది ఎవరికో చెప్పండి",
  "voice.micExample":
    "“రేపు మీటింగ్ ఉంది — రమేష్ మరియు ఉదయ్ కి పంపు.” ఇంగ్లీష్, హిందీ లేదా తెలుగులో మాట్లాడండి.",
  "voice.typeInstead": "బదులుగా టైప్ చేయండి",
  "voice.startRecording": "రికార్డింగ్ మొదలుపెట్టు",
  "voice.stopRecording": "రికార్డింగ్ ఆపు",
  "voice.recordingStatus": "రికార్డింగ్, {time}",
  "voice.heard": "విన్నది",
  "voice.noMatch": "మీ పరిచయాల్లో ఆ పేరుతో ఎవరూ లేరు.",
  "voice.pickInstead": "ఆ పేరుతో ఏమీ దొరకలేదు. ఎవరికో ఎంచుకోండి:",
  "voice.chooseFirst": "ఇది ఎవరి కోసమో ఎంచుకోండి.",
  "voice.errorStart": "రికార్డింగ్ మొదలు కాలేదు.",
  "voice.errorSave": "ఆ రికార్డింగ్ సేవ్ కాలేదు.",
  "voice.errorTranscribe": "ఆ మాటలు గుర్తించలేకపోయాం.",
  "voice.errorRoute": "ఇది ఎవరికో తెలుసుకోలేకపోయాం.",
  "voice.errorSend": "ఆ సందేశం పంపలేకపోయాం.",
  "voice.errorChoose": "ఇది ఎవరికో ఎంచుకోండి.",
  "voice.recipient": "ఎవరికి",
  "voice.recipients": "ఎవరెవరికి",
  "voice.errorHeardNothing":
    "ఏమీ వినిపించలేదు. మైక్‌కి కొంచెం దగ్గరగా మళ్లీ ప్రయత్నించండి.",
};

const CATALOGUES: Record<string, Catalogue> = {
  "en-IN": EN,
  "hi-IN": HI,
  "te-IN": TE,
};

export type Translator = (
  key: MessageKey,
  params?: Record<string, string | number>,
) => string;

interface I18nValue {
  language: string;
  t: Translator;
}

/** Substitute `{name}` placeholders. Shared so the translators cannot drift. */
function fill(
  template: string,
  params?: Record<string, string | number>,
): string {
  if (!params) return template;
  return Object.entries(params).reduce(
    (text, [name, replacement]) =>
      text.replaceAll(`{${name}}`, String(replacement)),
    template,
  );
}

/**
 * English, allocated once.
 *
 * Module-level rather than rebuilt per render, and that is load-bearing. A
 * translator closes over nothing but a module constant, so a fresh closure
 * each render is waste — but it is also a hazard, because `t` ends up in
 * dependency arrays. `reminder-panel` had exactly that: `refresh` memoised on
 * `[zone, t, fourViews]`, its effect on `[fourViews, refresh]`. A new `t` per
 * render meant a new `refresh` per render, an effect that re-ran every
 * render, and a `GET /v1/reminders` per iteration until Chrome ran out of
 * sockets. A constant ends the whole class of it.
 */
const ENGLISH_T: Translator = (key, params) =>
  // `EN` is `as const`, so the lookup narrows to a union of literals; `fill`
  // takes it from there.
  fill(EN[key] ?? key, params);

/**
 * What `useI18n` answers outside the provider. Also a constant, and for the
 * same reason — a new object here would give every sign-in screen a `t` that
 * changes identity on every render.
 */
const WITHOUT_PROVIDER: I18nValue = { language: FALLBACK_LANGUAGE, t: ENGLISH_T };

const I18nContext = createContext<I18nValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const language = user?.preferred_language ?? FALLBACK_LANGUAGE;

  const value = useMemo<I18nValue>(() => {
    const catalogue = CATALOGUES[language] ?? CATALOGUES[FALLBACK_LANGUAGE]!;

    // Falls through to English rather than showing a raw key: a missing
    // translation should look like an untranslated app, not a broken one.
    const t: Translator = (key, params) =>
      fill(catalogue[key] ?? EN[key] ?? key, params);

    return { language, t };
  }, [language]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const context = useContext(I18nContext);
  // Usable outside the provider — the sign-in screens render before there is
  // a user to have a language.
  if (!context) return WITHOUT_PROVIDER;
  return context;
}

export function useT(): Translator {
  return useI18n().t;
}

/**
 * English, whatever the reader's language is set to.
 *
 * Exists for one surface: voice routing. A person may *speak* Telugu, Hindi
 * or English, but the entire visible voice flow is English by product
 * decision — what the engine produces is English meaning, what the recipient
 * receives is English, and the review screen has to show the message exactly
 * as it will be delivered. Localising the chrome around an English message
 * would make the one screen that must not be ambiguous read as half
 * translated.
 *
 * Deliberately routed through the same catalogue rather than hardcoded
 * strings: the wording stays in one place, and re-enabling translation here
 * later is a one-line change rather than an archaeology exercise.
 */
export function useEnglishT(): Translator {
  return ENGLISH_T;
}
