"use client";

import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";

import DocumentUploader from "@/components/document-uploader";
import type { Dictionary, Locale } from "@/i18n";

import { useBusinessAccess } from "./business-context";
import { CONTEXT_HEADER } from "../lib/business-contract";

type Labels = Dictionary["documents"];
type ErrorCode = keyof Labels["errors"];

type Citation = {
  source_id: string;
  document_id: string;
  filename: string;
  page_number: number;
  chunk_index: number;
  score: number;
  text: string;
};

type RagResponse = {
  answer: string;
  citations: Citation[];
  insufficient_information: boolean;
  language: Locale;
};

type Result = RagResponse & { question: string };

type DocumentWorkspaceProps = {
  locale: Locale;
  labels: Labels;
};

const MAX_QUESTION_LENGTH = 2000;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isCitation(value: unknown): value is Citation {
  return (
    isRecord(value) &&
    typeof value.source_id === "string" &&
    typeof value.document_id === "string" &&
    typeof value.filename === "string" &&
    Number.isInteger(value.page_number) &&
    Number.isInteger(value.chunk_index) &&
    Number.isFinite(value.score) &&
    typeof value.text === "string"
  );
}

function isRagResponse(value: unknown, locale: Locale): value is RagResponse {
  return (
    isRecord(value) &&
    typeof value.answer === "string" &&
    value.answer.trim().length > 0 &&
    typeof value.insufficient_information === "boolean" &&
    value.language === locale &&
    Array.isArray(value.citations) &&
    value.citations.every(isCitation)
  );
}

function getErrorCode(
  value: unknown,
  status: number,
  errors: Labels["errors"],
): ErrorCode {
  if (
    isRecord(value) &&
    typeof value.error === "string" &&
    Object.hasOwn(errors, value.error)
  ) {
    return value.error as ErrorCode;
  }

  switch (status) {
    case 413:
      return "UPLOAD_TOO_LARGE";
    case 415:
      return "UNSUPPORTED_FORMAT";
    case 422:
      return "INVALID_DOCUMENT";
    case 503:
      return "BACKEND_UNAVAILABLE";
    case 504:
      return "REQUEST_TIMEOUT";
    default:
      return "RAG_FAILED";
  }
}

function Sources({ citations, labels }: {
  citations: Citation[];
  labels: Labels;
}) {
  if (!citations.length) return null;

  return (
    <section className="mt-6 border-t border-slate-200 pt-5">
      <h3 className="text-sm font-semibold text-slate-900">
        {labels.sources} ({citations.length})
      </h3>
      <ul className="mt-3 space-y-3">
        {citations.map((source, index) => (
          <li
            key={`${source.document_id}-${source.chunk_index}-${source.source_id}-${index}`}
            className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4"
          >
            <p className="text-sm font-semibold text-slate-900 [overflow-wrap:anywhere]">
              <bdi>{source.filename}</bdi>
            </p>
            <p className="mt-1 text-xs text-slate-600">
              {labels.page} {source.page_number} · {source.source_id}
            </p>

            <details className="group mt-3">
              <summary className="cursor-pointer rounded text-sm font-medium text-teal-800 hover:underline">
                <span className="group-open:hidden">{labels.showExcerpt}</span>
                <span className="hidden group-open:inline">{labels.hideExcerpt}</span>
              </summary>
              <p className="mt-3 whitespace-pre-wrap border-t border-slate-200 pt-3 text-sm leading-6 text-slate-700 [overflow-wrap:anywhere]">
                {source.text}
              </p>
            </details>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function DocumentWorkspace({
  locale,
  labels,
}: DocumentWorkspaceProps) {
  const access = useBusinessAccess();
  const [files, setFiles] = useState<File[]>([]);
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<ErrorCode | null>(null);
  const [pending, setPending] = useState(false);

  const questionId = useId();
  const questionRef = useRef<HTMLTextAreaElement>(null);
  const requestRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      requestRef.current?.abort();
      requestRef.current = null;
    };
  }, []);

  function changeFiles(next: File[]) {
    if (requestRef.current) return;
    setFiles(next);
    // Previous answers must not appear to refer to the new selection.
    setResult(null);
    setError(null);
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (requestRef.current) return;

    const submittedQuestion = question.trim();
    if (!files.length) {
      setError("MISSING_FILES");
      return;
    }
    if (!submittedQuestion || submittedQuestion.length > MAX_QUESTION_LENGTH) {
      setError("INVALID_REQUEST");
      return;
    }

    const controller = new AbortController();
    requestRef.current = controller;
    setPending(true);
    setError(null);
    setResult(null);

    // Every request includes the selected files: the backend builds its
    // temporary index for the current question.
    try {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      form.set("question", submittedQuestion);
      form.set("language", locale);

      const response = await fetch("/api/rag/ask", {
        method: "POST",
        ...(access ? { headers: { [CONTEXT_HEADER]: access.context } } : {}),
        body: form,
        signal: controller.signal,
      });

      const data: unknown = await response.json().catch(() => null);
      if (controller.signal.aborted) return;

      if (access && [401, 403].includes(response.status)) {
        access.denied(response.status);
        return;
      }
      if (!response.ok) {
        setError(getErrorCode(data, response.status, labels.errors));
        return;
      }

      if (!isRagResponse(data, locale)) {
        setError("INVALID_RAG_RESPONSE");
        return;
      }

      setResult({ ...data, question: submittedQuestion });
    } catch {
      if (!controller.signal.aborted) setError("NETWORK_ERROR");
    } finally {
      if (requestRef.current === controller) {
        requestRef.current = null;
        setPending(false);
      }
    }
  }

  function newQuestion() {
    setQuestion("");
    setResult(null);
    setError(null);
    questionRef.current?.focus();
  }

  return (
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)]">
      <DocumentUploader
        locale={locale}
        labels={labels}
        files={files}
        onFilesChange={changeFiles}
        disabled={pending}
      />

      <div className="min-w-0 space-y-6">
        <form
          onSubmit={submitQuestion}
          className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
        >
          <label
            htmlFor={questionId}
            className="block text-lg font-semibold text-slate-900"
          >
            {labels.question}
          </label>
          <textarea
            id={questionId}
            ref={questionRef}
            value={question}
            onChange={(event) => {
              setQuestion(event.target.value);
              setError(null);
              setResult(null);
            }}
            placeholder={labels.placeholder}
            rows={4}
            maxLength={MAX_QUESTION_LENGTH}
            disabled={pending}
            className="mt-3 w-full resize-y rounded-xl border border-slate-300 px-4 py-3 text-base leading-6 text-slate-900 outline-offset-2 focus:border-teal-700 disabled:bg-slate-50 disabled:opacity-70 sm:text-sm"
          />
          <p className="mt-1 text-right text-xs tabular-nums text-slate-600">
            {question.length}/{MAX_QUESTION_LENGTH}
          </p>

          {error && (
            <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800">
              {labels.errors[error]}
            </p>
          )}

          <div className="mt-4 flex flex-wrap items-center justify-end gap-3">
            {pending && (
              <button
                type="button"
                onClick={() => requestRef.current?.abort()}
                className="min-h-11 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
              >
                {labels.cancel}
              </button>
            )}
            <button
              type="submit"
              disabled={pending || !question.trim() || !files.length}
              className="min-h-11 rounded-lg bg-[#10243c] px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {labels.ask}
            </button>
          </div>
          {pending && (
            <div role="status" className="mt-4 flex items-center gap-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
              <span
                aria-hidden="true"
                className="size-5 shrink-0 rounded-full border-2 border-slate-300 border-t-teal-700 motion-safe:animate-spin"
              />
              <p>{labels.loading}</p>
            </div>
          )}
        </form>

        {result && (
          <section
            aria-live="polite"
            className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
          >
            <h2 className="text-xl font-semibold text-slate-900">
              {labels.answer}
            </h2>
            <p className="mt-2 text-sm text-slate-600 [overflow-wrap:anywhere]">
              {result.question}
            </p>
            <p className={`mt-4 whitespace-pre-wrap rounded-xl p-4 text-sm leading-7 [overflow-wrap:anywhere] ${
              result.insufficient_information
                ? "bg-amber-50 text-amber-900"
                : "bg-slate-50 text-slate-900"
            }`}>
              {result.answer}
            </p>
            <Sources citations={result.citations} labels={labels} />
            {!result.insufficient_information && (
              <p className="mt-4 text-xs leading-5 text-slate-600">
                {labels.verificationNotice}
              </p>
            )}
            <button
              type="button"
              onClick={newQuestion}
              className="mt-5 min-h-11 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              {labels.newQuestion}
            </button>
          </section>
        )}
      </div>
    </div>
  );
}
