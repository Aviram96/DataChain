const observed = new WeakSet<Promise<unknown>>();

/**
 * Next-segment prefetch is started with nobody awaiting it, and playback
 * ticks ask for the same promise again. Observe each promise once.
 * AbortError is cancellation. Any other rejection is reported by the caller.
 * The handler does not rethrow: a throw here would reject the promise
 * returned by catch, and that rejection would be unhandled too.
 */
export function settlePrefetch(
  task: Promise<unknown>,
  reportUnexpected: (error: unknown) => void
): void {
  if (observed.has(task)) {
    return;
  }
  observed.add(task);
  void task.catch((error: unknown) => {
    if (isAbortError(error)) {
      return;
    }
    reportUnexpected(error);
  });
}

export function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}
