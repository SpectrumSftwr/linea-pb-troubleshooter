import { useEffect, useRef } from "react";
import { AnimatePresence } from "motion/react";
import MessageBubble, { type Message } from "./MessageBubble";
import SuggestionChips from "./SuggestionChips";
import TypingIndicator from "./TypingIndicator";
import styles from "./ChatWindow.module.css";

type Props = {
  messages: Message[];
  loading: boolean;
  onPick: (text: string) => void;
};

export default function ChatWindow({ messages, loading, onPick }: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  const last = messages.at(-1);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, loading]);

  return (
    <div className={styles.window}>
      {messages.map((m) => (
        <MessageBubble key={m.id} message={m} />
      ))}
      <AnimatePresence>
        {/* Only the latest reply's chips are actionable */}
        {!loading && last?.role === "assistant" && last.suggestions?.length ? (
          <SuggestionChips key={`chips-${last.id}`} items={last.suggestions} onPick={onPick} />
        ) : null}
        {loading && <TypingIndicator key="typing" />}
      </AnimatePresence>
      <div ref={endRef} />
    </div>
  );
}
