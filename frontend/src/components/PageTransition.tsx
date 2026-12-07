import React, { ReactNode, useEffect, useRef } from "react";

export function PageTransition({
  routeKey,
  focusHeading = true,
  children,
}: {
  routeKey: string;
  focusHeading?: boolean;
  children: ReactNode;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const firstMount = useRef(true);

  useEffect(() => {
    if (firstMount.current) {
      firstMount.current = false;
      return;
    }
    if (!focusHeading || !wrapRef.current) return;
    const h1 = wrapRef.current.querySelector("h1");
    if (h1 instanceof HTMLElement) {
      if (!h1.hasAttribute("tabindex")) h1.setAttribute("tabindex", "-1");
      h1.focus({ preventScroll: true });
    }
  }, [routeKey, focusHeading]);

  return (
    <div key={routeKey} ref={wrapRef} className="page-transition">
      {children}
    </div>
  );
}
