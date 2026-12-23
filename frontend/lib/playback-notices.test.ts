import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  playbackNoticeClass,
  playbackNoticeHeading,
  playbackNoticeIconClass,
  playbackNoticeTone,
} from "./playback-notices.ts";

test("tampered segments use a red integrity warning", () => {
  assert.equal(playbackNoticeTone("tampered"), "integrity");
  assert.equal(
    playbackNoticeHeading("tampered"),
    "Integrity Verification Failed"
  );
  assert.match(playbackNoticeClass("integrity"), /border-red-600/);
  assert.match(playbackNoticeClass("integrity"), /bg-red-50/);
  assert.match(playbackNoticeIconClass("integrity"), /text-red-600/);
});

test("missing and unavailable segments use an amber warning", () => {
  for (const status of ["missing", "unavailable", "gap"] as const) {
    assert.equal(playbackNoticeTone(status), "caution");
  }
  assert.equal(playbackNoticeHeading("missing"), "Recording missing");
  assert.equal(playbackNoticeHeading("unavailable"), "Segment unavailable");
  assert.equal(playbackNoticeHeading("gap"), "Recording unavailable");
  assert.match(playbackNoticeClass("caution"), /border-amber-400/);
  assert.match(playbackNoticeClass("caution"), /bg-amber-50/);
  assert.match(playbackNoticeIconClass("caution"), /text-amber-700/);
});

test("an incomplete check is not labeled as tampering", () => {
  assert.equal(playbackNoticeTone("failed"), "integrity");
  assert.equal(playbackNoticeHeading("failed"), "Verification failed");
  assert.equal(playbackNoticeHeading(null), "Verification failed");
  assert.notEqual(
    playbackNoticeHeading("failed"),
    playbackNoticeHeading("tampered")
  );
});

test("the player keeps the warning copy and drops the gray hint style", () => {
  const source = readFileSync(
    new URL("../components/continuous-playback.tsx", import.meta.url),
    "utf8"
  );

  assert.match(source, /playbackNoticeHeading/);
  assert.match(source, /playbackNoticeClass/);
  assert.match(source, /WarningIcon/);
  assert.match(
    source,
    /Verification failed\. This part was not played\./
  );
  assert.match(source, /bg-black\/70/);
  assert.doesNotMatch(source, /bottom-16/);
  assert.match(source, /missingRecordingMessage/);
  assert.match(source, /interval\.detail/);
  assert.doesNotMatch(source, /ui\.hint/);
});
