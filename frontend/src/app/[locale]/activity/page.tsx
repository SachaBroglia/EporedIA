import { notFound } from "next/navigation";
import ActivityPanel from "@/components/activity-panel";
import { isLocale } from "@/i18n";

export default async function ActivityPage({ params }: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  return <ActivityPanel key={locale} locale={locale} />;
}
