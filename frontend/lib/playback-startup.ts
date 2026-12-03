/**
 * Open a playback session on a later macrotask.
 *
 * React Strict Mode runs an effect, cleans it up, and runs it again before
 * timers fire. Cancelling the first timer stops the duplicate playback request.
 * A timer that already fired is left alone; session cleanup still aborts it.
 */
export function schedulePlaybackStartup(start: () => void): () => void {
  const timer = setTimeout(start, 0);
  return () => {
    clearTimeout(timer);
  };
}
