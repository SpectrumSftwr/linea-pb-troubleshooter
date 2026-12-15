import { motion } from "motion/react";
import styles from "./MessageBubble.module.css";

export type Message = {
  id: number;
  role: "user" | "assistant";
  text: string;
  suggestions?: string[];
  error?: boolean;
};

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
    </motion.div>
  );
}
