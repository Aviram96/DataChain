import assert from "node:assert/strict";
import test from "node:test";

import { isAbortError, settlePrefetch } from "./playback-prefetch.ts";

test("an aborted next-segment prefetch is not an unhandled rejection", async () => {
  const unexpected: unknown[] = [];
  const unhandled: unknown[] = [];
  const onUnhandled = (reason: unknown) => {
    unhandled.push(reason);
  };
  process.on("unhandledRejection", onUnhandled);
  try {
    const aborted = Promise.reject(
      new DOMException("signal is aborted without reason", "AbortError")
    );
    settlePrefetch(aborted, (error) => {
      unexpected.push(error);
    });
    await flushMicrotasks();
    assert.equal(unexpected.length, 0);
    assert.equal(unhandled.length, 0);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});

test("AbortError raised while a prefetch is in flight is ignored", async () => {
  const unexpected: unknown[] = [];
  const unhandled: unknown[] = [];
  const onUnhandled = (reason: unknown) => {
    unhandled.push(reason);
  };
  process.on("unhandledRejection", onUnhandled);
  try {
    let rejectPrefetch: (error: unknown) => void = () => {};
    const pending = new Promise<string>((_resolve, reject) => {
      rejectPrefetch = reject;
    });
    settlePrefetch(pending, (error) => {
      unexpected.push(error);
    });
    const abort = new Error("signal is aborted without reason");
    abort.name = "AbortError";
    rejectPrefetch(abort);
    await flushMicrotasks();
    assert.equal(isAbortError(abort), true);
    assert.equal(unexpected.length, 0);
    assert.equal(unhandled.length, 0);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});

test("an unexpected prefetch failure is reported and does not reject again", async () => {
  const unexpected: unknown[] = [];
  const unhandled: unknown[] = [];
  const onUnhandled = (reason: unknown) => {
    unhandled.push(reason);
  };
  process.on("unhandledRejection", onUnhandled);
  try {
    const failure = new Error("Could not play this part.");
    settlePrefetch(Promise.reject(failure), (error) => {
      unexpected.push(error);
    });
    await flushMicrotasks();
    assert.deepEqual(unexpected, [failure]);
    assert.equal(unhandled.length, 0);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});

test("repeated playback ticks observe one prefetch once", async () => {
  const unexpected: unknown[] = [];
  const failure = new Error("Could not play this part.");
  let rejectPrefetch: (error: unknown) => void = () => {};
  const pending = new Promise<string>((_resolve, reject) => {
    rejectPrefetch = reject;
  });
  const report = (error: unknown) => {
    unexpected.push(error);
  };
  settlePrefetch(pending, report);
  settlePrefetch(pending, report);
  rejectPrefetch(failure);
  await flushMicrotasks();
  assert.deepEqual(unexpected, [failure]);
});

test("a fulfilled prefetch does not report anything", async () => {
  const unexpected: unknown[] = [];
  settlePrefetch(Promise.resolve("blob:ok"), (error) => {
    unexpected.push(error);
  });
  await flushMicrotasks();
  assert.equal(unexpected.length, 0);
});

function flushMicrotasks(): Promise<void> {
  return new Promise((resolve) => {
    setImmediate(resolve);
  });
}
