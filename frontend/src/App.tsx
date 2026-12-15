import { useEffect, useRef, useState } from "react";
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import { getSuggestions, sendChat } from "./api";
import ChatInput from "./components/ChatInput";
import ChatWindow from "./components/ChatWindow";
import type { Message } from "./components/MessageBubble";
import SuggestionChips from "./components/SuggestionChips";
import styles from "./App.module.css";

const RETRY = "Retry";

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const [starters, setStarters] = useState<string[]>([]);
  const [version, setVersion] = useState<string | null>(null);
  // Question asked before we knew the version, answered once the user gives one
  const [pendingQuery, setPendingQuery] = useState<string | null>(null);
  const nextId = useRef(0);
  const lastFailed = useRef<string | null>(null);

  useEffect(() => {
    getSuggestions().then(setStarters).catch(() => setStarters([]));
  }, []);

  function append(message: Omit<Message, "id">) {
    setMessages((m) => [...m, { ...message, id: nextId.current++ }]);
  }

  async function send(text: string, { echo = true } = {}) {
    if (loading) return;
    if (echo) append({ role: "user", text });
    setLoading(true);
    try {
      const res = await sendChat({ message: text, version, pending_query: pendingQuery });
      if (res.needs_version) {
        setPendingQuery(pendingQuery ?? text);
      } else if (res.version) {
        // Rejections (blocked, too long…) carry no version; keep what we remembered
        setVersion(res.version);
        setPendingQuery(null);
      }
      append({
        role: "assistant",
        text: res.reply,
        answerId: res.answer_id,
        steps: res.steps,
        suggestions: res.suggestions,
        citations: res.citations,
      });
    } catch (err) {
      lastFailed.current = text;
      append({
        role: "assistant",
        text: `Something went wrong: ${(err as Error).message}`,
        suggestions: [RETRY],
        error: true,
      });
    } finally {
      setLoading(false);
    }
  }

  function pick(text: string) {
    if (text === RETRY && lastFailed.current) send(lastFailed.current, { echo: false });
    else send(text);
  }

  const empty = messages.length === 0;
  const composer = (
    <motion.div layoutId="composer" className={styles.composer}>
      <ChatInput
        onSend={send}
        disabled={loading}
        placeholder={pendingQuery ? "Which version? e.g. 4.1" : "Describe the issue…"}
      />
    </motion.div>
  );

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup>
        <div className={styles.page}>
          <header className={styles.header}>
            <span className={styles.brand}>Linea PB Troubleshooter</span>
            <AnimatePresence>
              {version && (
                <motion.span
                  className={styles.badge}
                  initial={{ opacity: 0, scale: 0.6 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.6 }}
                  transition={{ type: "spring", stiffness: 500, damping: 25 }}
                >
                  Linea PB v{version}
                  <button
                    type="button"
                    className={styles.clear}
                    onClick={() => setVersion(null)}
                    aria-label="Clear machine version"
                  >
                    ✕
                  </button>
                </motion.span>
              )}
            </AnimatePresence>
          </header>

          <main className={styles.main}>
            <AnimatePresence mode="popLayout">
              {empty ? (
                <motion.section
                  key="hero"
                  className={styles.hero}
                  exit={{ opacity: 0, y: -16, transition: { duration: 0.2 } }}
                >
                  <motion.h1
                    className={styles.title}
                    initial={{ opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                  >
                    What's wrong with your machine?
                  </motion.h1>
                  <motion.p
                    className={styles.subtitle}
                    initial={{ opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: 0.05 }}
                  >
                    Answers come from the Linea PB operating manuals, parts catalogs and install guide.
                  </motion.p>
                  {composer}
                  {starters.length > 0 && (
                    <SuggestionChips items={starters} onPick={pick} disabled={loading} align="center" />
                  )}
                </motion.section>
              ) : (
                <ChatWindow key="chat" messages={messages} loading={loading} onPick={pick} />
              )}
            </AnimatePresence>
          </main>

          {!empty && <footer className={styles.footer}>{composer}</footer>}
        </div>
      </LayoutGroup>
    </MotionConfig>
  );
}
