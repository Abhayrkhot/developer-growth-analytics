import type { ReactNode } from "react";

export function Note({ children }: { children: ReactNode }) {
  return (
    <aside className="note" role="note">
      {children}
    </aside>
  );
}
