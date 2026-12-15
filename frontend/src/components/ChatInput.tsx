import { useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { motion } from "motion/react";
import styles from "./ChatInput.module.css";

type Props = {
  onSend: (text: string) => void;
  disabled: boolean;
  placeholder: string;
};

const MAX_HEIGHT = 160;

export default function ChatInput({ onSend, disabled, placeholder }: Props) {
  const [value, setValue] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  // Grow with the content up to MAX_HEIGHT, then scroll
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  }, [value]);

  function submit(e?: FormEvent) {
    e?.preventDefault();
    const text = value.trim();
    if (!text || disabled) return;
    onSend(text);
    setValue("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
  }

  const canSend = value.trim().length > 0 && !disabled;

  return (
    <form className={styles.form} onSubmit={submit}>
      <textarea
        ref={ref}
        className={styles.input}
        rows={1}
        value={value}
        placeholder={placeholder}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={onKeyDown}
        aria-label="Message"
      />
      <motion.button
        type="submit"
        className={styles.send}
        disabled={!canSend}
        animate={{ scale: canSend ? 1 : 0.9, opacity: canSend ? 1 : 0.5 }}
        whileTap={{ scale: 0.88 }}
        aria-label="Send"
      >
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <path d="M12 19V5M5 12l7-7 7 7" fill="none" stroke="currentColor" strokeWidth="2.2"
            strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </motion.button>
    </form>
  );
}
