'use client';

import { createContext, useContext, useMemo, type ReactNode } from 'react';

import { useAuth } from './auth';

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

export const FALLBACK_LANGUAGE = 'en-IN';

const EN = {
  'chat.title': 'Chats',
  'chat.startByEmail': 'Start a chat by email',
  'chat.start': 'Start',
  'chat.newGroup': 'New group',
  'chat.sendByVoice': 'Send by voice',
  'chat.noConversations': 'No conversations yet',
  'chat.noConversationsHint': "Enter someone's email above to start talking to them.",
  'chat.pickOne': 'Pick a conversation',
  'chat.pickOneHint':
    "Or start a new one with someone's email address. Speak to send a message to whoever you name.",
  'chat.noMessages': 'No messages yet',
  'chat.messagePlaceholder': 'Message',
  'chat.send': 'Send',
  'chat.members': 'Members',
  'chat.memberCount': '{count} members',
  'chat.deleted': 'This message was deleted',
  'chat.signedInAs': 'Signed in as {name}',
  'chat.profile': 'Profile',
  'chat.live': 'Live',
  'chat.reconnecting': 'Reconnecting',
  'chat.offline': 'Offline',

  'message.translate': 'Translate',
  'message.translating': 'Translating',
  'message.showOriginal': 'Show original',
  'message.listen': 'Listen',
  'message.alreadyInYourLanguage': 'Already in your language',
  'message.speechUnavailable': 'Reading aloud is not available yet',

  'profile.title': 'Your profile',
  'profile.displayName': 'Display name',
  'profile.status': 'Status',
  'profile.language': 'Language',
  'profile.languageHint': 'Voice messages and document summaries come back in this language.',
  'profile.nameVariants': 'Other ways people say your name',
  'profile.nameVariantsHint':
    'Comma separated. Voice routing checks these too, so a name said differently still reaches you.',
  'profile.save': 'Save changes',
  'profile.saving': 'Saving',
  'profile.saved': 'Saved.',
  'profile.signOut': 'Sign out',
} as const;

export type MessageKey = keyof typeof EN;
type Catalogue = Record<MessageKey, string>;

const HI: Catalogue = {
  ...EN,
  'chat.title': 'बातचीत',
  'chat.startByEmail': 'ईमेल से बातचीत शुरू करें',
  'chat.start': 'शुरू करें',
  'chat.newGroup': 'नया समूह',
  'chat.sendByVoice': 'बोलकर भेजें',
  'chat.noConversations': 'अभी कोई बातचीत नहीं',
  'chat.noConversationsHint': 'बात शुरू करने के लिए ऊपर किसी का ईमेल लिखें।',
  'chat.pickOne': 'कोई बातचीत चुनें',
  'chat.pickOneHint':
    'या ऊपर किसी का ईमेल लिखकर नई बातचीत शुरू करें। बोलकर भी भेज सकते हैं।',
  'chat.noMessages': 'अभी कोई संदेश नहीं',
  'chat.messagePlaceholder': 'संदेश',
  'chat.send': 'भेजें',
  'chat.members': 'सदस्य',
  'chat.memberCount': '{count} सदस्य',
  'chat.deleted': 'यह संदेश हटा दिया गया',
  'chat.signedInAs': '{name} के रूप में साइन इन',
  'chat.profile': 'प्रोफ़ाइल',
  'chat.live': 'लाइव',
  'chat.reconnecting': 'फिर से जुड़ रहे हैं',
  'chat.offline': 'ऑफ़लाइन',
  'message.translate': 'अनुवाद करें',
  'message.translating': 'अनुवाद हो रहा है',
  'message.showOriginal': 'मूल दिखाएं',
  'message.listen': 'सुनें',
  'message.alreadyInYourLanguage': 'पहले से आपकी भाषा में',
  'message.speechUnavailable': 'पढ़कर सुनाना अभी उपलब्ध नहीं है',
  'profile.title': 'आपकी प्रोफ़ाइल',
  'profile.displayName': 'नाम',
  'profile.status': 'स्थिति',
  'profile.language': 'भाषा',
  'profile.languageHint': 'आवाज़ संदेश और दस्तावेज़ सारांश इसी भाषा में आएंगे।',
  'profile.nameVariants': 'आपका नाम और किन तरीकों से कहा जाता है',
  'profile.nameVariantsHint':
    'अल्पविराम से अलग करें। आवाज़ से भेजते समय ये भी देखे जाते हैं।',
  'profile.save': 'सहेजें',
  'profile.saving': 'सहेजा जा रहा है',
  'profile.saved': 'सहेजा गया।',
  'profile.signOut': 'साइन आउट',
};

const TE: Catalogue = {
  ...EN,
  'chat.title': 'సంభాషణలు',
  'chat.startByEmail': 'ఇమెయిల్‌తో సంభాషణ మొదలుపెట్టండి',
  'chat.start': 'మొదలుపెట్టు',
  'chat.newGroup': 'కొత్త సమూహం',
  'chat.sendByVoice': 'మాట్లాడి పంపండి',
  'chat.noConversations': 'ఇంకా సంభాషణలు లేవు',
  'chat.noConversationsHint': 'మాట్లాడటం మొదలుపెట్టడానికి పైన ఇమెయిల్ ఇవ్వండి.',
  'chat.pickOne': 'ఒక సంభాషణ ఎంచుకోండి',
  'chat.pickOneHint':
    'లేదా పైన ఇమెయిల్ ఇచ్చి కొత్త సంభాషణ మొదలుపెట్టండి. మాట్లాడి కూడా పంపవచ్చు.',
  'chat.noMessages': 'ఇంకా సందేశాలు లేవు',
  'chat.messagePlaceholder': 'సందేశం',
  'chat.send': 'పంపు',
  'chat.members': 'సభ్యులు',
  'chat.memberCount': '{count} సభ్యులు',
  'chat.deleted': 'ఈ సందేశం తొలగించబడింది',
  'chat.signedInAs': '{name}గా సైన్ ఇన్ అయ్యారు',
  'chat.profile': 'ప్రొఫైల్',
  'chat.live': 'లైవ్',
  'chat.reconnecting': 'మళ్లీ కలుపుతోంది',
  'chat.offline': 'ఆఫ్‌లైన్',
  'message.translate': 'అనువదించు',
  'message.translating': 'అనువదిస్తోంది',
  'message.showOriginal': 'అసలుది చూపించు',
  'message.listen': 'వినండి',
  'message.alreadyInYourLanguage': 'ఇప్పటికే మీ భాషలో ఉంది',
  'message.speechUnavailable': 'చదివి వినిపించడం ఇంకా అందుబాటులో లేదు',
  'profile.title': 'మీ ప్రొఫైల్',
  'profile.displayName': 'పేరు',
  'profile.status': 'స్థితి',
  'profile.language': 'భాష',
  'profile.languageHint': 'వాయిస్ సందేశాలు, పత్రాల సారాంశాలు ఈ భాషలోనే వస్తాయి.',
  'profile.nameVariants': 'మీ పేరును ఇంకా ఎలా పిలుస్తారు',
  'profile.nameVariantsHint':
    'కామాతో వేరు చేయండి. వాయిస్ ద్వారా పంపేటప్పుడు ఇవి కూడా చూస్తాం.',
  'profile.save': 'సేవ్ చేయి',
  'profile.saving': 'సేవ్ అవుతోంది',
  'profile.saved': 'సేవ్ అయ్యింది.',
  'profile.signOut': 'సైన్ అవుట్',
};

const CATALOGUES: Record<string, Catalogue> = {
  'en-IN': EN,
  'hi-IN': HI,
  'te-IN': TE,
};

export type Translator = (key: MessageKey, params?: Record<string, string | number>) => string;

interface I18nValue {
  language: string;
  t: Translator;
}

const I18nContext = createContext<I18nValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const language = user?.preferred_language ?? FALLBACK_LANGUAGE;

  const value = useMemo<I18nValue>(() => {
    const catalogue = CATALOGUES[language] ?? CATALOGUES[FALLBACK_LANGUAGE]!;

    const t: Translator = (key, params) => {
      // Falls through to English rather than showing a raw key: a missing
      // translation should look like an untranslated app, not a broken one.
      const template = catalogue[key] ?? EN[key] ?? key;
      if (!params) return template;
      return Object.entries(params).reduce(
        (text, [name, replacement]) => text.replaceAll(`{${name}}`, String(replacement)),
        template,
      );
    };

    return { language, t };
  }, [language]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const context = useContext(I18nContext);
  // Usable outside the provider — the sign-in screens render before there is
  // a user to have a language.
  if (!context) return { language: FALLBACK_LANGUAGE, t: (key) => EN[key] ?? key };
  return context;
}

export function useT(): Translator {
  return useI18n().t;
}
