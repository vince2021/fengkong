import { useEffect, useState } from "react";

type Resource<T> = {
  data: T | null;
  status: "idle" | "loading" | "ready" | "error";
};

// Each read-only showcase settles independently. Cleanup also prevents a late
// response from a previous attempt or identity from replacing the current view.
export function useSalesDemoResource<T>(enabled: boolean, load: (signal?: AbortSignal) => Promise<T>) {
  const [attempt, setAttempt] = useState(0);
  const [resource, setResource] = useState<Resource<T>>({ data: null, status: enabled ? "loading" : "idle" });

  useEffect(() => {
    if (!enabled) {
      setResource({ data: null, status: "idle" });
      return;
    }
    const controller = new AbortController();
    let active = true;
    setResource({ data: null, status: "loading" });
    const timeout = setTimeout(() => {
      if (!active) return;
      active = false;
      controller.abort();
      setResource({ data: null, status: "error" });
    }, 20_000);
    void Promise.resolve().then(() => {
      if (!active) return null;
      return load(controller.signal);
    }).then((data) => {
      if (active && data !== null) setResource({ data, status: "ready" });
    }).catch(() => {
      if (active) setResource({ data: null, status: "error" });
    }).finally(() => clearTimeout(timeout));
    return () => {
      active = false;
      clearTimeout(timeout);
      controller.abort();
    };
  }, [enabled, load, attempt]);

  return {
    data: enabled ? resource.data : null,
    status: enabled ? resource.status : "idle" as const,
    retry: () => setAttempt((value) => value + 1),
  };
}
