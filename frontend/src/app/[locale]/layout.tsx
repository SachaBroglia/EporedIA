import type { Metadata } from "next";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import AppShell from "@/components/app-shell";
import BusinessGate, { BusinessProvider } from "@/components/business-gate";
import { demoEnabled } from "@/lib/business-proxy";
import { getDictionary, isLocale, locales } from "@/i18n";

import "../globals.css";

export const dynamic = "force-dynamic";

type LocaleLayoutProps = {
  children: ReactNode;
  params: Promise<{ locale: string }>;
};

export function generateStaticParams() {
  return locales.map((locale) => ({ locale }));
}

export async function generateMetadata({
  params,
}: Pick<LocaleLayoutProps, "params">): Promise<Metadata> {
  const { locale } = await params;

  if (!isLocale(locale)) {
    notFound();
  }

  return getDictionary(locale).metadata;
}

export default async function LocaleLayout({
  children,
  params,
}: LocaleLayoutProps) {
  const { locale } = await params;

  if (!isLocale(locale)) {
    notFound();
  }

  return (
    <html lang={locale} translate="no" className="h-full antialiased">
      <body className="min-h-full">
        <BusinessProvider demo={demoEnabled(process.env)}>
          <AppShell locale={locale}>
            <BusinessGate locale={locale}>{children}</BusinessGate>
          </AppShell>
        </BusinessProvider>
      </body>
    </html>
  );
}