import OverviewModules from "@/components/overview-modules";
import { activityLabels } from "@/components/activity-labels";
import { archiveLabels } from "@/components/archive-labels";
import { notFound } from "next/navigation";

import { getDictionary, isLocale } from "@/i18n";

type OverviewPageProps = {
  params: Promise<{ locale: string }>;
};

export default async function OverviewPage({
  params,
}: OverviewPageProps) {
  const { locale } = await params;

  if (!isLocale(locale)) {
    notFound();
  }

  const dictionary = getDictionary(locale);

  const modules = [
    {
      id: "assistant" as const,
      title: dictionary.navigation.assistant,
      description: dictionary.dashboard.assistantDescription,
      href: `/${locale}/assistant`,
    },
    {
      id: "documents" as const,
      title: dictionary.navigation.documents,
      description: dictionary.dashboard.documentsDescription,
      href: `/${locale}/documents`,
    },
    {
      id: "archive" as const,
      title: archiveLabels[locale].title,
      description: archiveLabels[locale].description,
      href: `/${locale}/archive`,
    },
    {
      id: "activity" as const,
      title: activityLabels[locale].title,
      description: activityLabels[locale].description,
      href: `/${locale}/activity`,
    },
  ];

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">
          {dictionary.dashboard.title}
        </h1>

        <p className="mt-2 text-slate-600">
          {dictionary.dashboard.description}
        </p>
      </header>

      <OverviewModules modules={modules} open={dictionary.common.open} />
    </div>
  );
}