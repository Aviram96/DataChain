"use client";

import { useId, type ReactNode } from "react";

import { ui } from "@/lib/ui";

type ConfirmPanelProps = {
  title: string;
  description: ReactNode;
  confirmLabel: string;
  busyLabel: string;
  busy: boolean;
  tone: "primary" | "danger";
  onConfirm: () => void;
  onCancel: () => void;
};

export function ConfirmPanel({
  title,
  description,
  confirmLabel,
  busyLabel,
  busy,
  tone,
  onConfirm,
  onCancel,
}: ConfirmPanelProps) {
  const titleId = useId();
  const descriptionId = useId();

  return (
    <div
      role="group"
      aria-labelledby={titleId}
      aria-describedby={descriptionId}
      className="mt-3 w-full max-w-md rounded-xl border border-landing-ink/10 bg-white p-3"
    >
      <h3
        id={titleId}
        className="text-sm font-bold tracking-tight text-landing-ink [overflow-wrap:anywhere]"
      >
        {title}
      </h3>
      <p
        id={descriptionId}
        className="mt-1 text-sm font-normal leading-relaxed text-landing-ink/80 [overflow-wrap:anywhere]"
      >
        {description}
      </p>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={onCancel}
          className={`${ui.btnSecondary} w-full`}
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className={`${tone === "danger" ? ui.btnDanger : ui.btnPrimary} w-full`}
        >
          {busy ? busyLabel : confirmLabel}
        </button>
      </div>
    </div>
  );
}
