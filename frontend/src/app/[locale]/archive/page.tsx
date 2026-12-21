import { notFound } from "next/navigation";

import ArchiveWorkspace from "@/components/archive-workspace";
import { archiveLabels } from "@/components/archive-labels";
import { isLocale } from "@/i18n";

export default async function ArchivePage({ params }: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = archiveLabels[locale];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">{t.title}</h1>
        <p className="mt-2 text-slate-600">{t.description}</p>
      </header>
      <ArchiveWorkspace key={locale} locale={locale} />
    </div>
  );
}
