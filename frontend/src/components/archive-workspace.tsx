"use client";

import { useState } from "react";
import ArchiveCatalog from "./archive-catalog";
import ArchiveUpload from "./archive-upload";
import { catalogLabels } from "./archive-catalog-labels";
import { useBusinessAccess } from "./business-context";

export default function ArchiveWorkspace({ locale }: { locale: keyof typeof catalogLabels }) {
  const access = useBusinessAccess();
  const [revision, setRevision] = useState(0);
  if (!access?.companyId) return null;
  return (
    <div className="space-y-5">
      {access.canUploadArchive && <details className="rounded-xl border border-slate-200 bg-white p-4">
        <summary className="cursor-pointer font-medium text-teal-800">{catalogLabels[locale].add}</summary>
        <div className="mt-4"><ArchiveUpload locale={locale} onSaved={() => setRevision((n) => n + 1)} /></div>
      </details>}
      <ArchiveCatalog key={revision} locale={locale} />
    </div>
  );
}
