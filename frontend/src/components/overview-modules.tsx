"use client";

import Link from "next/link";
import type { BusinessModule } from "../lib/business-contract";
import { useModuleAccess } from "./business-gate";

type Module = {
  id: BusinessModule;
  title: string;
  description: string;
  href: string;
};

export default function OverviewModules({ modules, open }: {
  modules: Module[];
  open: string;
}) {
  const canAccess = useModuleAccess();
  const visible = modules.filter((module) => canAccess(module.id));

  if (!visible.length) return null;
  return (
    <div className="grid gap-6 sm:grid-cols-2">
      {visible.map((module) => (
        <article
          key={module.id}
          className="flex flex-col rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
        >
          <h2 className="text-xl font-semibold text-slate-900">{module.title}</h2>
          <p className="mt-3 flex-1 text-sm leading-6 text-slate-600">{module.description}</p>
          <div className="mt-6">
            <Link
              href={module.href}
              className="inline-flex rounded-lg bg-[#10243c] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-700"
            >
              {open}
            </Link>
          </div>
        </article>
      ))}
    </div>
  );
}
