import assert from "node:assert/strict";
import test from "node:test";

import { schedulePlaybackStartup } from "./playback-startup.ts";

test("Strict Mode setup, cleanup, and setup starts one playback request", async () => {
  let requests = 0;
  const start = () => {
    requests += 1;
  };

  const cancelFirst = schedulePlaybackStartup(start);
  cancelFirst();
  const cancelSecond = schedulePlaybackStartup(start);
  await macrotask();

  assert.equal(requests, 1);
  cancelSecond();
  await macrotask();
  assert.equal(requests, 1);
});

test("cleanup before the macrotask starts no playback request", async () => {
  let requests = 0;
  const cancel = schedulePlaybackStartup(() => {
    requests += 1;
  });
  cancel();
  await macrotask();
  assert.equal(requests, 0);
});

function macrotask(): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, 0);
  });
}
