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
  documents: {
    description: string;
    uploadTitle: string;
    dropzone: string;
    dropActive: string;
    selectFiles: string;
    takePhoto: string;
    formats: string;
    limits: string;
    privacyNotice: string;
    selectedFiles: string;
    noFiles: string;
    totalSize: string;
    removeFile: string;
    clearFiles: string;
    question: string;
    placeholder: string;
    ask: string;
    loading: string;
    cancel: string;
    retry: string;
    answer: string;
    insufficientInformation: string;
    sources: string;
    page: string;
    showExcerpt: string;
    hideExcerpt: string;
    verificationNotice: string;
    newQuestion: string;
    clearAll: string;
    errors: {
      INVALID_CONTENT_TYPE: string;
      INVALID_FORM: string;
      INVALID_REQUEST: string;
      MISSING_FILES: string;
      TOO_MANY_FILES: string;
      INVALID_FILE: string;
      UNSUPPORTED_FORMAT: string;
      UPLOAD_TOO_LARGE: string;
      INVALID_DOCUMENT: string;
      OCR_UNAVAILABLE: string;
      REQUEST_TIMEOUT: string;
      RAG_FAILED: string;
      INVALID_RAG_RESPONSE: string;
      BACKEND_UNAVAILABLE: string;
      DUPLICATE_FILE: string;
      NETWORK_ERROR: string;
      UNKNOWN: string;
    };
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
    documents: {
      description:
        "Fai una domanda sui tuoi documenti e verifica la risposta nelle fonti.",
      uploadTitle: "Carica documenti",
      dropzone: "Trascina qui i file",
      dropActive: "Rilascia i file per aggiungerli",
      selectFiles: "Scegli file",
      takePhoto: "Scatta una foto",
      formats: "PDF, JPG, JPEG e PNG",
      limits: "Fino a 10 file, 10 MiB per file e 25 MiB in totale.",
      privacyNotice: "Per le prove usa solo documenti con dati fittizi.",
      selectedFiles: "File selezionati",
      noFiles: "Nessun file selezionato",
      totalSize: "Dimensione totale",
      removeFile: "Rimuovi {filename}",
      clearFiles: "Rimuovi tutti i file",
      question: "La tua domanda",
      placeholder: "Qual è la scadenza per il pagamento della fattura?",
      ask: "Chiedi a EporedIA",
      loading:
        "EporedIA sta analizzando i documenti. Potrebbero servire alcuni minuti.",
      cancel: "Annulla richiesta",
      retry: "Riprova",
      answer: "Risposta",
      insufficientInformation:
        "I documenti selezionati non contengono informazioni sufficienti per rispondere.",
      sources: "Fonti",
      page: "Pagina",
      showExcerpt: "Mostra estratto",
      hideExcerpt: "Nascondi estratto",
      verificationNotice: "Verifica importi e date nel documento originale.",
      newQuestion: "Nuova domanda",
      clearAll: "Ricomincia",
      errors: {
        INVALID_CONTENT_TYPE:
          "Usa il modulo di caricamento per inviare i documenti.",
        INVALID_FORM:
          "Caricamento non riuscito. Seleziona di nuovo i file e riprova.",
        INVALID_REQUEST:
          "Inserisci una domanda da 1 a 2.000 caratteri e seleziona italiano o inglese.",
        MISSING_FILES: "Seleziona almeno un documento.",
        TOO_MANY_FILES: "Puoi selezionare al massimo 10 file.",
        INVALID_FILE: "Uno dei file è vuoto o non valido. Rimuovilo e riprova.",
        UNSUPPORTED_FORMAT: "Scegli un file PDF, JPG, JPEG o PNG.",
        UPLOAD_TOO_LARGE:
          "Riduci la dimensione dei file. Il limite è di 10 MiB per file e 25 MiB in totale.",
        INVALID_DOCUMENT:
          "Controlla che i documenti siano leggibili e senza duplicati. Prova a caricarne uno alla volta.",
        OCR_UNAVAILABLE:
          "Il riconoscimento del testo non è disponibile. Riprova più tardi.",
        REQUEST_TIMEOUT: "Tempo di attesa scaduto. Riprova con meno pagine.",
        RAG_FAILED: "Non è stato possibile completare l’analisi. Riprova.",
        INVALID_RAG_RESPONSE: "La risposta ricevuta non è valida. Riprova.",
        BACKEND_UNAVAILABLE:
          "Il servizio documenti non è raggiungibile. Riprova più tardi.",
        DUPLICATE_FILE: "Hai già selezionato questo file.",
        NETWORK_ERROR: "Controlla la connessione e riprova.",
        UNKNOWN: "Si è verificato un errore imprevisto. Riprova.",
      },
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
    documents: {
      description:
        "Ask a question about your documents and check the answer against the sources.",
      uploadTitle: "Upload documents",
      dropzone: "Drag and drop files here",
      dropActive: "Drop files to add them",
      selectFiles: "Choose files",
      takePhoto: "Take a photo",
      formats: "PDF, JPG, JPEG and PNG",
      limits: "Up to 10 files, 10 MiB per file and 25 MiB in total.",
      privacyNotice: "Use only documents with fictional data for testing.",
      selectedFiles: "Selected files",
      noFiles: "No files selected",
      totalSize: "Total size",
      removeFile: "Remove {filename}",
      clearFiles: "Remove all files",
      question: "Your question",
      placeholder: "When is the invoice due?",
      ask: "Ask EporedIA",
      loading: "EporedIA is analyzing the documents. This may take a few minutes.",
      cancel: "Cancel request",
      retry: "Try again",
      answer: "Answer",
      insufficientInformation:
        "The selected documents do not provide enough information to answer this question.",
      sources: "Sources",
      page: "Page",
      showExcerpt: "Show excerpt",
      hideExcerpt: "Hide excerpt",
      verificationNotice: "Check amounts and dates against the original document.",
      newQuestion: "New question",
      clearAll: "Start over",
      errors: {
        INVALID_CONTENT_TYPE: "Use the upload form to send your documents.",
        INVALID_FORM: "Upload failed. Select the files again and retry.",
        INVALID_REQUEST:
          "Enter a question of 1 to 2,000 characters and select Italian or English.",
        MISSING_FILES: "Select at least one document.",
        TOO_MANY_FILES: "You can select up to 10 files.",
        INVALID_FILE:
          "One of the files is empty or invalid. Remove it and try again.",
        UNSUPPORTED_FORMAT: "Choose a PDF, JPG, JPEG or PNG file.",
        UPLOAD_TOO_LARGE:
          "Reduce the file size. The limit is 10 MiB per file and 25 MiB in total.",
        INVALID_DOCUMENT:
          "Check that the documents are readable and there are no duplicates. Try uploading one at a time.",
        OCR_UNAVAILABLE: "Text recognition is unavailable. Try again later.",
        REQUEST_TIMEOUT: "The request timed out. Try again with fewer pages.",
        RAG_FAILED: "Document analysis could not be completed. Try again.",
        INVALID_RAG_RESPONSE: "The response was invalid. Try again.",
        BACKEND_UNAVAILABLE:
          "The document service is unavailable. Try again later.",
        DUPLICATE_FILE: "You have already selected this file.",
        NETWORK_ERROR: "Check your connection and try again.",
        UNKNOWN: "An unexpected error occurred. Try again.",
      },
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
