import { motion } from "motion/react";
import styles from "./SuggestionChips.module.css";

type Props = {
  items: string[];
  onPick: (text: string) => void;
  disabled?: boolean;
  align?: "center" | "start";
};

const list = {
  hidden: {},
  show: { transition: { staggerChildren: 0.06, delayChildren: 0.1 } },
};

const chip = {
  hidden: { opacity: 0, y: 10, scale: 0.95 },
  show: { opacity: 1, y: 0, scale: 1 },
};

export default function SuggestionChips({ items, onPick, disabled, align = "start" }: Props) {
  return (
    <motion.div
      className={styles.chips}
      style={{ justifyContent: align === "center" ? "center" : "flex-start" }}
      variants={list}
      initial="hidden"
      animate="show"
      exit={{ opacity: 0, y: 8, transition: { duration: 0.15 } }}
    >
      {items.map((text) => (
        <motion.button
          key={text}
          type="button"
          className={styles.chip}
          variants={chip}
          whileHover={{ y: -2 }}
          whileTap={{ scale: 0.96 }}
          disabled={disabled}
          onClick={() => onPick(text)}
        >
          {text}
        </motion.button>
      ))}
    </motion.div>
  );
}
