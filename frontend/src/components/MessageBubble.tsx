import { motion } from "motion/react";
import type { Citation } from "../api";
import styles from "./MessageBubble.module.css";

export type Message = {
  id: number;
  role: "user" | "assistant";
  text: string;
  suggestions?: string[];
  citations?: Citation[];
  error?: boolean;
};

function pages({ page_start, page_end }: Citation) {
  return page_start === page_end ? `p. ${page_start}` : `p. ${page_start}–${page_end}`;
}

export default function MessageBubble({ message }: { message: Message }) {
  const isUser = message.role === "user";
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
      {message.citations?.length ? (
        <ol className={styles.citations}>
          {message.citations.map((c, i) => (
            <li key={i} className={styles.citation}>
              <details>
                <summary>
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
    </motion.div>
  );
}
