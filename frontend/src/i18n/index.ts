export const locales = ["it", "en"] as const;

export type Locale = (typeof locales)[number];

export const defaultLocale: Locale = "it";

export const languageNames: Record<Locale, string> = {
  it: "Italiano",
  en: "English",
};

export function isLocale(value: string): value is Locale {
  return locales.some((locale) => locale === value);
}

export type Dictionary = {
  metadata: {
    title: string;
    description: string;
  };
  navigation: {
    overview: string;
    assistant: string;
    documents: string;
    inventory: string;
    contracts: string;
    settings: string;
  };
  dashboard: {
    title: string;
    description: string;
    assistantDescription: string;
    documentsDescription: string;
  };
  assistant: {
    description: string;
    question: string;
    placeholder: string;
    send: string;
    clear: string;
    loading: string;
    empty: string;
    user: string;
    error: string;
    timeout: string;
    unavailable: string;
    historyNotice: string;
  };
  common: {
    language: string;
    comingSoon: string;
    open: string;
  };
};

const dictionaries: Record<Locale, Dictionary> = {
  it: {
    metadata: {
      title: "EporedIA",
      description:
        "Piattaforma intelligente per la gestione aziendale.",
    },
    navigation: {
      overview: "Panoramica",
      assistant: "Assistente AI",
      documents: "Documenti",
      inventory: "Magazzino",
      contracts: "Contratti",
      settings: "Impostazioni",
    },
    dashboard: {
      title: "Panoramica",
      description:
        "Accedi agli strumenti intelligenti per le tue attività aziendali.",
      assistantDescription:
        "Interagisci con l'intelligenza artificiale.",
      documentsDescription:
        "Carica, analizza e interroga i tuoi documenti.",
    },
    assistant: {
      description:
        "Il tuo assistente intelligente per le attività aziendali.",
      question: "La tua domanda",
      placeholder: "Scrivi qui la tua domanda...",
      send: "Invia",
      clear: "Cancella cronologia",
      loading: "EporedIA sta elaborando la risposta...",
      empty: "Scrivi una domanda per iniziare.",
      user: "Tu",
      error: "Non è stato possibile ottenere una risposta. Riprova.",
      timeout: "Tempo di risposta superato. Riprova.",
      unavailable: "Il servizio AI non è disponibile.",
      historyNotice:
        "Ogni domanda viene elaborata indipendentemente. La cronologia è temporanea.",
    },
    common: {
      language: "Lingua",
      comingSoon: "In sviluppo",
      open: "Apri",
    },
  },

  en: {
    metadata: {
      title: "EporedIA",
      description:
        "Intelligent business management platform.",
    },
    navigation: {
      overview: "Overview",
      assistant: "AI Assistant",
      documents: "Documents",
      inventory: "Inventory",
      contracts: "Contracts",
      settings: "Settings",
    },
    dashboard: {
      title: "Overview",
      description:
        "Access intelligent tools for your business operations.",
      assistantDescription:
        "Interact with artificial intelligence.",
      documentsDescription:
        "Upload, analyze and query your documents.",
    },
    assistant: {
      description:
        "Your intelligent assistant for business operations.",
      question: "Your question",
      placeholder: "Write your question here...",
      send: "Send",
      clear: "Clear history",
      loading: "EporedIA is generating a response...",
      empty: "Write a question to get started.",
      user: "You",
      error: "Unable to generate a response. Please try again.",
      timeout: "The request timed out. Please try again.",
      unavailable: "The AI service is unavailable.",
      historyNotice:
        "Each question is processed independently. History is temporary.",
    },
    common: {
      language: "Language",
      comingSoon: "In development",
      open: "Open",
    },
  },
};

export function getDictionary(locale: Locale): Dictionary {
  return dictionaries[locale];
}