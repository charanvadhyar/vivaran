import { addToClaude, addToCursor, addToVsCode } from "@/lib/connect";
import { Button } from "../ui/Button";
import styles from "./AddToApps.module.css";

/** The one-click way in: "Add to Claude", and quieter links for the other apps that have one. */
export function AddToApps({ size = "lg" }: { size?: "md" | "lg" }) {
  return (
    <div className={styles.wrap}>
      <Button href={addToClaude()} target="_blank" rel="noopener" variant="primary" size={size}>Add to Claude</Button>
      <span className={styles.others}>
        or <a href={addToCursor()} target="_blank" rel="noopener">Cursor</a>
        {" · "}<a href={addToVsCode()} target="_blank" rel="noopener">VS Code</a>
        {" · "}<a href="/dashboard#how">ChatGPT (two steps)</a>
      </span>
    </div>
  );
}
