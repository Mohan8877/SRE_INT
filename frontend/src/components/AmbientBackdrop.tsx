import React from "react";

export function AmbientBackdrop({
  variant = "hero",
  local = false,
}: {
  variant?: "hero" | "auth" | "header";
  local?: boolean;
}) {
  return (
    <div
      className={`ambient-backdrop ambient-backdrop--${variant}${local ? " ambient-backdrop--local" : ""}`}
      aria-hidden="true"
    >
      <div className="ambient-aurora-glow" />
      <div className="ambient-crimson-glow" />
      <div className="ambient-rays-aurora" />
      <div className="ambient-rays-crimson" />
    </div>
  );
}
