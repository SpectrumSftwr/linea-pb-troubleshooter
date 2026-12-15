import { useState } from "react";
import { motion } from "motion/react";
import { sendFeedback } from "../api";
import styles from "./Rating.module.css";

const SCORES = [1, 2, 3, 4, 5];

type Status = "idle" | "sending" | "sent" | "error";

// 1-5 "did this help?" survey under a generated answer. Re-rating replaces the earlier score.
export default function Rating({ answerId }: { answerId: string }) {
  const [rating, setRating] = useState<number | null>(null);
  const [status, setStatus] = useState<Status>("idle");

  async function rate(score: number) {
    setRating(score);
    setStatus("sending");
    try {
      await sendFeedback(answerId, score);
      setStatus("sent");
    } catch {
      setStatus("error");
    }
  }

  return (
    <div className={styles.rating} role="group" aria-label="Did this help? Rate from 1 to 5">
      <span className={styles.label}>Did this help?</span>
      <div className={styles.scale}>
        <span className={styles.hint} aria-hidden="true">Not at all</span>
        {SCORES.map((score) => (
          <motion.button
            key={score}
            type="button"
            className={`${styles.score} ${rating === score ? styles.selected : ""}`}
            whileTap={{ scale: 0.9 }}
            disabled={status === "sending"}
            aria-pressed={rating === score}
            onClick={() => rate(score)}
          >
            {score}
          </motion.button>
        ))}
        <span className={styles.hint} aria-hidden="true">Fixed it</span>
      </div>
      <span className={styles.status} aria-live="polite">
        {status === "sent" && "Thanks for the feedback"}
        {status === "error" && "Couldn't send, try again"}
      </span>
    </div>
  );
}
