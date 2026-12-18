import { notFound } from "next/navigation";

import AssistantChat from "@/components/assistant-chat";
import { getDictionary, isLocale } from "@/i18n";

type AssistantPageProps = {
  params: Promise<{ locale: string }>;
};

export default async function AssistantPage({
  params,
}: AssistantPageProps) {
  const { locale } = await params;

  if (!isLocale(locale)) {
    notFound();
  }

  const dictionary = getDictionary(locale);

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">
          {dictionary.navigation.assistant}
        </h1>

        <p className="mt-2 text-slate-600">
          {dictionary.assistant.description}
        </p>
      </header>

      <AssistantChat
        key={locale}
        locale={locale}
        labels={dictionary.assistant}
      />
    </div>
  );
}