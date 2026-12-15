import { useState } from "react";
import { motion } from "motion/react";
import type { Citation, Step } from "../api";
import Rating from "./Rating";
import styles from "./MessageBubble.module.css";

export type Message = {
  id: number;
  role: "user" | "assistant";
  text: string;
  answerId?: string | null;
  steps?: Step[];
  suggestions?: string[];
  citations?: Citation[];
  error?: boolean;
};

function pages({ page_start, page_end }: Citation) {
  return page_start === page_end ? `p. ${page_start}` : `p. ${page_start}–${page_end}`;
}

export default function MessageBubble({ message }: { message: Message }) {
  const isUser = message.role === "user";
  // Citations the user expanded, by 1-based number; a step's [n] opens its citation
  const [open, setOpen] = useState<Set<number>>(new Set());
  const citeId = (n: number) => `cite-${message.id}-${n}`;

  function toggle(n: number, isOpen: boolean) {
    setOpen((prev) => {
      const next = new Set(prev);
      if (isOpen) next.add(n);
      else next.delete(n);
      return next;
    });
  }

  function showCitation(n: number) {
    toggle(n, true);
    document.getElementById(citeId(n))?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  const className = [
    styles.bubble,
    isUser ? styles.user : styles.assistant,
    message.error ? styles.error : "",
  ].join(" ");

  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: 12, x: isUser ? 12 : -12 }}
      animate={
        message.error
          ? { opacity: 1, y: 0, x: [0, -6, 6, -4, 4, 0] }
          : { opacity: 1, y: 0, x: 0 }
      }
      transition={
        message.error ? { duration: 0.4 } : { type: "spring", stiffness: 380, damping: 30 }
      }
    >
      {message.text}
      {message.steps?.length ? (
        <ol className={styles.steps}>
          {message.steps.map((s, i) => (
            <li key={i} className={styles.step}>
              {s.text}
              {s.sources.map((n) => (
                <button
                  key={n}
                  type="button"
                  className={styles.ref}
                  onClick={() => showCitation(n)}
                  aria-label={`Show source ${n}`}
                >
                  [{n}]
                </button>
              ))}
              {!s.grounded && (
                <div className={styles.weak}>
                  Loosely matches the cited section, double-check it in the manual.
                </div>
              )}
            </li>
          ))}
        </ol>
      ) : null}
      {message.citations?.length ? (
        <ol className={styles.citations}>
          {message.citations.map((c, i) => (
            <li key={i} id={citeId(i + 1)} className={styles.citation}>
              <details open={open.has(i + 1)} onToggle={(e) => toggle(i + 1, e.currentTarget.open)}>
                <summary>
                  <span className={styles.citeNumber}>[{i + 1}]</span>{" "}
                  <span className={styles.citationTitle}>{c.title}</span>
                  {c.version && <span className={styles.meta}> · v{c.version}</span>}
                  <span className={styles.meta}> · {pages(c)}</span>
                  {c.section && <div className={styles.section}>{c.section}</div>}
                </summary>
                <p className={styles.snippet}>{c.snippet}</p>
              </details>
            </li>
          ))}
        </ol>
      ) : null}
      {message.answerId && <Rating answerId={message.answerId} />}
    </motion.div>
  );
}
