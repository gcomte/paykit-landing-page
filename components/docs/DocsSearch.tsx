"use client";

import { useId, useLayoutEffect, useRef, useState, type ComponentProps, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { RootProvider } from "fumadocs-ui/provider/next";
import type { SharedProps } from "fumadocs-ui/contexts/search";
import { isSearchHit, searchQueryLimit, searchTrackLabels, type SearchHit } from "./search-contract";
import styles from "./docs.module.css";

type Results = { kind: "idle" | "loading" | "error" } | { kind: "results"; hits: SearchHit[] };

function DocsLink({ href = "#", prefetch = false, ...props }: ComponentProps<"a"> & { prefetch?: boolean }) {
  // Keep the wordmark's soft navigation without speculatively requesting the
  // landing page while a reader is viewing or capturing documentation.
  return <Link {...props} href={href} prefetch={prefetch} />;
}

export function DocsProvider({ children }: { children: ReactNode }) {
  return (
    <RootProvider components={{ Link: DocsLink }} theme={{ enabled: false }}
      search={{ SearchDialog: DocsSearch, preload: false }}>
      {children}
    </RootProvider>
  );
}

function DocsSearch({ open, onOpenChange }: SharedProps) {
  if (!open) return null;
  return <SearchPanel dismiss={() => onOpenChange(false)} />;
}

function SearchPanel({ dismiss }: { dismiss: () => void }) {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const pending = useRef<AbortController | null>(null);
  const [query, setQuery] = useState("");

  const [result, setResult] = useState<Results>({ kind: "idle" });

  useLayoutEffect(() => {
    const modal = dialog.current;
    const opener = document.activeElement;
    modal?.showModal();
    input.current?.focus();
    return () => {
      pending.current?.abort();
      modal?.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);

  async function search(terms: string) {
    pending.current?.abort();
    if (!terms.trim()) {
      setResult({ kind: "idle" });
      return;
    }
    const request = new AbortController();
    pending.current = request;
    setResult({ kind: "loading" });
    let failure: "transport" | "status" | "response" = "transport";
    try {
      const response = await fetch("/docs/search", {
        method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: terms, scope: "all" }), signal: request.signal,
      });
      failure = "status";
      if (!response.ok) throw new Error();
      failure = "response";
      const hits: unknown = await response.json();
      if (!Array.isArray(hits) || !hits.every(isSearchHit)) throw new Error();
      if (!request.signal.aborted) setResult({ kind: "results", hits });
    } catch {
      if (request.signal.aborted) return;
      console.warn("[docs-search] request unavailable", failure);
      setResult({ kind: "error" });
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void search(query);
  }

  const status = result.kind === "results"
    ? result.hits.length ? `Showing ${result.hits.length} ${result.hits.length === 1 ? "result" : "results"}.` : "No matching pages."
    : result.kind === "error" ? "Search is unavailable. Try again."
    : result.kind === "loading" ? "Searching…" : "Search Released and Coming soon documentation.";

  return (
    <dialog ref={dialog} className={styles.searchDialog} aria-labelledby={`${id}-title`} onCancel={(event) => {
      event.preventDefault();
      dismiss();
    }}>
      <div className={styles.searchHeader}>
        <h2 id={`${id}-title`}>Search documentation</h2>
        <button type="button" onClick={dismiss}>Close</button>
      </div>
      <form className={styles.searchForm} onSubmit={submit}>
        <label>
          Search terms
          <input ref={input} type="search" value={query} maxLength={searchQueryLimit} onKeyDown={(event) => {
            // Search inputs can consume Escape to clear their value before
            // the dialog sees a cancel. Close it in one press instead.
            if (event.key === "Escape" && !event.nativeEvent.isComposing) {
              event.preventDefault();
              dismiss();
            }
          }} onChange={(event) => {
            pending.current?.abort();
            setQuery(event.target.value);
            setResult({ kind: "idle" });
          }} />
        </label>
        <button type="submit">Search</button>
      </form>
      <p className={styles.searchStatus} role="status">{status}</p>
      {result.kind === "results" && result.hits.length > 0 && (
        <ul className={styles.searchResults}>
          {result.hits.map((hit) => (
            <li key={hit.url}><a href={hit.url}>
              <strong>{hit.title}</strong>
              <span>{searchTrackLabels[hit.track]} · {hit.version}</span>
            </a></li>
          ))}
        </ul>
      )}
    </dialog>
  );
}
