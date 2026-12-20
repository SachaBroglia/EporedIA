import { notFound } from "next/navigation";

import AccountPanel from "@/components/account-panel";
import { accountLabels } from "@/components/account-labels";
import { isLocale } from "@/i18n";

export default async function AccountPage({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ notice?: string | string[] }>;
}) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const labels = accountLabels[locale];
  const { notice } = await searchParams;
  const safeNotice = notice === "failed" || notice === "unavailable" || notice === "throttled" ? notice : undefined;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-3xl font-semibold text-slate-900">{labels.title}</h1>
        <p className="mt-2 text-slate-600">{labels.description}</p>
      </header>
      <AccountPanel key={locale} locale={locale} notice={safeNotice} />
    </div>
  );
}
