import { useCallback, useEffect, useRef, useState } from 'react';

export type CopyFeedbackState = 'copied' | 'error';

/**
 * Manages independent per-key clipboard copy status with unmount-safe timeouts
 * and explicit permission/API failure handling.
 */
export function useCopyFeedback(timeoutMs = 2400) {
  const [feedbackMap, setFeedbackMap] = useState<Record<string, CopyFeedbackState>>({});
  const timersRef = useRef<Record<string, number>>({});

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      for (const timerId of Object.values(timers)) {
        window.clearTimeout(timerId);
      }
    };
  }, []);

  const copyText = useCallback(
    async (key: string, text: string) => {
      if (timersRef.current[key] !== undefined) {
        window.clearTimeout(timersRef.current[key]);
      }

      try {
        if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
          throw new Error('Clipboard API unavailable');
        }
        await navigator.clipboard.writeText(text);
        setFeedbackMap((prev) => ({ ...prev, [key]: 'copied' }));
      } catch {
        setFeedbackMap((prev) => ({ ...prev, [key]: 'error' }));
      }

      timersRef.current[key] = window.setTimeout(() => {
        setFeedbackMap((prev) => {
          const next = { ...prev };
          delete next[key];
          return next;
        });
        delete timersRef.current[key];
      }, timeoutMs);
    },
    [timeoutMs]
  );

  const getStatus = useCallback(
    (key: string): CopyFeedbackState | undefined => feedbackMap[key],
    [feedbackMap]
  );

  return { copyText, getStatus };
}
