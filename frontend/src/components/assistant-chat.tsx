"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

import type { Dictionary, Locale } from "@/i18n";

import { useBusinessAccess } from "./business-context";
import { CONTEXT_HEADER } from "../lib/business-contract";

const MAX_PROMPT_LENGTH = 2000;

type ChatTurn = {
  id: string;
  question: string;
  answer: string;
};

type AssistantChatProps = {
  locale: Locale;
  labels: Dictionary["assistant"];
};

function MessageBubble({
  label,
  text,
  isUser = false,
}: {
  label: string;
  text: string;
  isUser?: boolean;
}) {
  return (
    <div
      className={`max-w-[90%] rounded-2xl px-5 py-4 ${
        isUser
          ? "ml-auto bg-[#10243c] text-white"
          : "mr-auto border border-slate-200 bg-white text-slate-900"
      }`}
    >
      <p className="mb-2 text-sm font-semibold">{label}</p>

      <p className="whitespace-pre-wrap break-words text-sm leading-6">
        {text}
      </p>
    </div>
  );
}

export default function AssistantChat({
  locale,
  labels,
}: AssistantChatProps) {
  const access = useBusinessAccess();
  const [prompt, setPrompt] = useState("");
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const requestRef = useRef<AbortController | null>(null);

  const isLoading = pending !== null;

  useEffect(() => {
    return () => requestRef.current?.abort();
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const question = prompt.trim();

    if (
      !question ||
      prompt.length > MAX_PROMPT_LENGTH ||
      requestRef.current
    ) {
      return;
    }

    const controller = new AbortController();

    requestRef.current = controller;

    setPending(question);
    setError(null);

    try {
      const response = await fetch("/api/generate", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(access ? { [CONTEXT_HEADER]: access.context } : {}),
        },
        body: JSON.stringify({
          prompt: question,
          language: locale,
        }),
        signal: controller.signal,
      });

      if (controller.signal.aborted) return;
      if (access && [401, 403].includes(response.status)) {
        access.denied(response.status);
        return;
      }
      if (!response.ok) {
        setError(
          response.status === 504
            ? labels.timeout
            : response.status === 503 || response.status === 502
              ? labels.unavailable
              : labels.error,
        );

        return;
      }

      const data: unknown = await response.json();
      if (controller.signal.aborted) return;

      if (
        typeof data !== "object" ||
        data === null ||
        !("answer" in data) ||
        typeof data.answer !== "string" ||
        !data.answer.trim()
      ) {
        setError(labels.error);
        return;
      }

      const turn: ChatTurn = {
        id: crypto.randomUUID(),
        question,
        answer: data.answer.trim(),
      };

      setTurns((previous) => [...previous, turn]);
      setPrompt("");
    } catch {
      if (!controller.signal.aborted) {
        setError(labels.error);
      }
    } finally {
      requestRef.current = null;

      if (!controller.signal.aborted) {
        setPending(null);
      }
    }
  }

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex justify-end border-b border-slate-200 p-4">
        <button
          type="button"
          disabled={isLoading || turns.length === 0}
          onClick={() => {
            setTurns([]);
            setError(null);
          }}
          className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40"
        >
          {labels.clear}
        </button>
      </div>

      <div
        role="log"
        aria-live="polite"
        aria-label="EporedIA"
        className="min-h-72 space-y-5 bg-slate-50 p-4 md:p-6"
      >
        {turns.length === 0 && !isLoading && (
          <p className="py-16 text-center text-sm text-slate-500">
            {labels.empty}
          </p>
        )}

        {turns.map((turn) => (
          <div key={turn.id} className="space-y-3">
            <MessageBubble
              label={labels.user}
              text={turn.question}
              isUser
            />

            <MessageBubble
              label="EporedIA"
              text={turn.answer}
            />
          </div>
        ))}

        {pending !== null && (
          <div className="space-y-3">
            <MessageBubble
              label={labels.user}
              text={pending}
              isUser
            />

            <p role="status" className="text-sm text-slate-500">
              {labels.loading}
            </p>
          </div>
        )}
      </div>

      <form
        onSubmit={handleSubmit}
        className="space-y-4 border-t border-slate-200 p-4 md:p-6"
      >
        <label
          htmlFor="assistant-prompt"
          className="block text-sm font-semibold text-slate-700"
        >
          {labels.question}
        </label>

        <textarea
          id="assistant-prompt"
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          placeholder={labels.placeholder}
          maxLength={MAX_PROMPT_LENGTH}
          disabled={isLoading}
          rows={4}
          className="w-full resize-y rounded-xl border border-slate-300 p-4 text-slate-900 placeholder:text-slate-400 disabled:bg-slate-50"
        />

        {error && (
          <p
            role="alert"
            className="rounded-lg bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}

        <div className="flex items-center justify-between gap-4">
          <span className="text-xs text-slate-500">
            {prompt.length}/{MAX_PROMPT_LENGTH}
          </span>

          <button
            type="submit"
            disabled={isLoading || !prompt.trim()}
            className="rounded-xl bg-[#10243c] px-6 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {labels.send}
          </button>
        </div>

        <p className="text-xs leading-5 text-slate-500">
          {labels.historyNotice}
        </p>
      </form>
    </section>
  );
}