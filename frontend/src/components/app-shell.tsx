"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import type { ReactNode } from "react";

import {
  getDictionary,
  languageNames,
  locales,
  type Locale,
} from "@/i18n";

import { CompanySelector, useModuleAccess } from "./business-gate";
import { activityLabels } from "./activity-labels";
import { archiveLabels } from "./archive-labels";

type AppShellProps = {
  locale: Locale;
  children: ReactNode;
};

export default function AppShell({
  locale,
  children,
}: AppShellProps) {
  const dictionary = getDictionary(locale);

  const pathname = usePathname() ?? `/${locale}`;

  const [menuOpen, setMenuOpen] = useState(false);

  const canAccess = useModuleAccess();
  const activeModules = [
    {
      label: dictionary.navigation.overview,
      href: `/${locale}`,
    },
    ...(canAccess("assistant") ? [{
      label: dictionary.navigation.assistant,
      href: `/${locale}/assistant`,
    }] : []),
    ...(canAccess("documents") ? [{
      label: dictionary.navigation.documents,
      href: `/${locale}/documents`,
    }] : []),
    ...(canAccess("archive") ? [{
      label: archiveLabels[locale].title,
      href: `/${locale}/archive`,
    }] : []),
    ...(canAccess("activity") ? [{
      label: activityLabels[locale].title,
      href: `/${locale}/activity`,
    }] : []),
    {
      label: "Account",
      href: `/${locale}/account`,
    },
  ];

  const plannedModules = [
    dictionary.navigation.inventory,
    dictionary.navigation.contracts,
    dictionary.navigation.settings,
  ];

  const currentPath = pathname.startsWith(`/${locale}/`)
    ? pathname.slice(`/${locale}`.length)
    : "";

  return (
    <div className="min-h-screen md:grid md:grid-cols-[240px_minmax(0,1fr)]">
      <aside className="bg-[#10243c] p-4 text-slate-100 md:p-6">
        <div className="flex items-center justify-between gap-4">
          <Link
            href={`/${locale}`}
            onClick={() => setMenuOpen(false)}
            className="text-2xl font-bold tracking-tight"
          >
            Epored<span className="text-teal-300">IA</span>
          </Link>

          <button
            type="button"
            aria-expanded={menuOpen}
            aria-controls="app-navigation"
            onClick={() => setMenuOpen((previous) => !previous)}
            className="rounded-lg border border-white/20 px-4 py-2 text-sm font-medium md:hidden"
          >
            Menu
          </button>
        </div>

        <nav
          id="app-navigation"
          className={`mt-6 space-y-6 md:mt-8 md:block ${
            menuOpen ? "block" : "hidden"
          }`}
        >
          <ul className="space-y-2">
            {activeModules.map((module) => {
              const isActive = pathname === module.href;

              return (
                <li key={module.href}>
                  <Link
                    href={module.href}
                    onClick={() => setMenuOpen(false)}
                    aria-current={isActive ? "page" : undefined}
                    className={`block rounded-lg px-4 py-3 text-sm font-medium ${
                      isActive
                        ? "bg-white/10 text-white"
                        : "text-slate-300 hover:bg-white/5"
                    }`}
                  >
                    {module.label}
                  </Link>
                </li>
              );
            })}
          </ul>

          <div>
            <p className="mb-3 text-xs font-medium uppercase tracking-wide text-slate-400">
              {dictionary.common.comingSoon}
            </p>

            <ul className="flex flex-wrap gap-2 md:flex-col">
              {plannedModules.map((module) => (
                <li
                  key={module}
                  className="rounded-lg px-4 py-2 text-sm text-slate-300"
                >
                  {module}
                </li>
              ))}
            </ul>
          </div>
        </nav>
      </aside>

      <div className="min-w-0">
        <header className="flex items-center justify-end gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <nav
            aria-label={dictionary.common.language}
            className="flex items-center gap-2"
          >
            {locales.map((item) => (
              <Link
                key={item}
                href={`/${item}${currentPath}`}
                aria-current={item === locale ? "page" : undefined}
                className={`rounded-lg px-3 py-2 text-sm font-medium ${
                  item === locale
                    ? "bg-[#10243c] text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {languageNames[item]}
              </Link>
            ))}
          </nav>
        </header>

        <main className="mx-auto max-w-7xl p-4 md:p-10">
          <CompanySelector locale={locale} />
          {children}
        </main>
      </div>
    </div>
  );
}