"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

/** Applies a smooth 0.2s fade-and-slide transition on route changes. */
export function PageTransition({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div key={pathname} className="resq-page-enter">
      {children}
    </div>
  );
}
