import type { PlaybackStatus } from "./recordings-api";

/** Tampered or incomplete checks use red. Missing footage uses amber. */
export type PlaybackNoticeTone = "integrity" | "caution";

export type PlaybackNoticeStatus = PlaybackStatus | "gap" | null;

export function playbackNoticeTone(
  status: PlaybackNoticeStatus
): PlaybackNoticeTone {
  if (status === "tampered" || status === "failed" || status === null) {
    return "integrity";
  }
  return "caution";
}

export function playbackNoticeHeading(status: PlaybackNoticeStatus): string {
  if (status === "tampered") {
    return "Integrity Verification Failed";
  }
  if (status === "missing") {
    return "Recording missing";
  }
  if (status === "unavailable") {
    return "Segment unavailable";
  }
  if (status === "gap") {
    return "Recording unavailable";
  }
  return "Verification failed";
}

const NOTICE_LAYOUT =
  "flex items-start gap-3 rounded-xl border p-3 text-sm leading-5 text-landing-ink";

export function playbackNoticeClass(tone: PlaybackNoticeTone): string {
  if (tone === "integrity") {
    return `${NOTICE_LAYOUT} border-red-600 bg-red-50`;
  }
  return `${NOTICE_LAYOUT} border-amber-400 bg-amber-50`;
}

export function playbackNoticeIconClass(tone: PlaybackNoticeTone): string {
  if (tone === "integrity") {
    return "mt-0.5 h-5 w-5 shrink-0 text-red-600";
  }
  return "mt-0.5 h-5 w-5 shrink-0 text-amber-700";
}
