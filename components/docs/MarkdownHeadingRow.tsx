"use client";

import { useLayoutEffect, useRef, useState } from "react";
import styles from "./docs.module.css";

const fullLabel = "View as Markdown";

export function MarkdownHeadingRow({ group, href }: { group: string; href: string }) {
  const slot = useRef<HTMLDivElement>(null);
  const full = useRef<HTMLSpanElement>(null);
  const [compact, setCompact] = useState(false);

  useLayoutEffect(() => {
    const available = slot.current!;
    const label = full.current!;
    const update = () => setCompact(label.getBoundingClientRect().width > available.getBoundingClientRect().width);
    // Observe the article column and the full label (including font changes),
    // not the viewport or the currently displayed label.
    const observer = new ResizeObserver(update);
    observer.observe(available);
    observer.observe(label);
    update();
    return () => observer.disconnect();
  }, []);

  return (
    <div className={styles.headingRow}>
      <p className={styles.eyebrow}>{group}</p>
      <div className={styles.markdownSlot} ref={slot}>
        <span aria-hidden="true" className={styles.markdownMeasure} ref={full}>{fullLabel}</span>
        <a href={href} className={styles.markdownAction}>{compact ? "Markdown" : fullLabel}</a>
      </div>
    </div>
  );
}
