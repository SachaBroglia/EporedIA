import Link from "next/link";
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
      title: dictionary.navigation.assistant,
      description: dictionary.dashboard.assistantDescription,
      href: `/${locale}/assistant`,
    },
    {
      title: dictionary.navigation.documents,
      description: dictionary.dashboard.documentsDescription,
      href: `/${locale}/documents`,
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

      <div className="grid gap-6 sm:grid-cols-2">
        {modules.map((module) => (
          <article
            key={module.title}
            className="flex flex-col rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
          >
            <h2 className="text-xl font-semibold text-slate-900">
              {module.title}
            </h2>

            <p className="mt-3 flex-1 text-sm leading-6 text-slate-600">
              {module.description}
            </p>

            <div className="mt-6">
              {module.href ? (
                <Link
                  href={module.href}
                  className="inline-flex rounded-lg bg-[#10243c] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-700"
                >
                  {dictionary.common.open}
                </Link>
              ) : (
                <p className="text-sm font-medium text-slate-500">
                  {dictionary.common.comingSoon}
                </p>
              )}
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}