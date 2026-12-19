import { notFound } from "next/navigation";

import DocumentWorkspace from "@/components/document-workspace";
import { getDictionary, isLocale } from "@/i18n";

type DocumentsPageProps = {
  params: Promise<{ locale: string }>;
};

export default async function DocumentsPage({
  params,
}: DocumentsPageProps) {
  const { locale } = await params;

  if (!isLocale(locale)) {
    notFound();
  }

  const dictionary = getDictionary(locale);

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">
          {dictionary.navigation.documents}
        </h1>

        <p className="mt-2 text-slate-600">
          {dictionary.documents.description}
        </p>
      </header>

      <DocumentWorkspace
        key={locale}
        locale={locale}
        labels={dictionary.documents}
      />
    </div>
  );
}