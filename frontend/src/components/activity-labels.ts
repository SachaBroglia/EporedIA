import type { ActivityAction } from "../lib/activity-contract";

export const activityLabels = {
  it: {
    title: "Registro attività", description: "Consulta le ultime operazioni aziendali e gli accessi negati.",
    refresh: "Aggiorna", loading: "Caricamento del registro…", error: "Registro non disponibile. Riprova.",
    limited: "Troppe richieste. Attendi prima di aggiornare.", all: "Tutti", success: "Riuscite", denied: "Negate",
    ok: "Riuscita", no: "Negata", operation: "Operazione", time: "Data e ora", user: "ID utente", outcome: "Esito",
    search: "Cerca operazione o ID", clear: "Azzera filtri", empty: "Nessuna attività registrata.",
    none: "Nessun evento corrisponde ai filtri.", details: "Dettagli", event: "ID evento", site: "ID sede",
    resource: "ID risorsa", company: "ID azienda", scope: "Intera azienda", recent: "Ultimi 50 eventi · Ora locale",
    count: "Eventi visibili", review: "Ogni consultazione viene registrata.",
    actions: {
      "company.select": "Selezione azienda", "audit.read": "Consultazione registro",
      "archive.ready": "Archiviazione documento", "archive.list": "Consultazione archivio",
      "archive.download": "Download documento", "archive.ask": "Domanda all’archivio",
      "archive.upload": "Caricamento in archivio", "archive.read_check": "Verifica lettura archivio",
      "archive.upload_check": "Verifica caricamento in archivio", "assistant.generate": "Richiesta all’assistente IA",
      "documents.upload": "Caricamento temporaneo", "documents.ask": "Analisi documenti",
      "assistant.check": "Verifica accesso all’assistente", "documents.upload_check": "Verifica caricamento temporaneo",
      "documents.ask_check": "Verifica accesso all’analisi",
    } satisfies Record<ActivityAction, string>,
  },
  en: {
    title: "Activity log", description: "Review recent company operations and access denials.",
    refresh: "Refresh", loading: "Loading activity…", error: "Activity log unavailable. Please try again.",
    limited: "Too many requests. Wait before refreshing.", all: "All", success: "Successful", denied: "Denied",
    ok: "Success", no: "Denied", operation: "Operation", time: "Date and time", user: "User ID", outcome: "Outcome",
    search: "Search operation or ID", clear: "Clear filters", empty: "No activity recorded.",
    none: "No events match these filters.", details: "Details", event: "Event ID", site: "Site ID",
    resource: "Resource ID", company: "Company ID", scope: "Company-wide", recent: "Latest 50 events · Local time",
    count: "Visible events", review: "Each review is logged.",
    actions: {
      "company.select": "Company selection", "audit.read": "Activity log review",
      "archive.ready": "Document archived", "archive.list": "Archive catalog review",
      "archive.download": "Document download", "archive.ask": "Archive question",
      "archive.upload": "Archive upload", "archive.read_check": "Archive read check",
      "archive.upload_check": "Archive upload check", "assistant.generate": "AI assistant request",
      "documents.upload": "Temporary upload", "documents.ask": "Document analysis",
      "assistant.check": "Assistant access check", "documents.upload_check": "Temporary upload check",
      "documents.ask_check": "Document analysis check",
    } satisfies Record<ActivityAction, string>,
  },
} as const;
