import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { manualRequest, readSpan, spanFields } from "../manual-keyup-model.js";

const EMPTY_FIELDS = spanFields(null);

export function useMarking(scope, disabled) {
  const [draft, setDraft] = useState(null);
  const [preview, setPreview] = useState(null);
  const active = draft?.scope === scope;
  useLayoutEffect(() => { setDraft(null); }, [scope]);
  const onComplete = useCallback(({ t0, t1 }) => {
    const fields = spanFields({ t0: +t0.toFixed(6), t1: +t1.toFixed(6) });
    setDraft((current) => current ? { ...current, fields } : null);
  }, []);
  const marking = active && !disabled;
  return {
    active, marking,
    fields: active ? draft.fields : EMPTY_FIELDS,
    span: active ? (marking && preview) || readSpan(draft.fields) : null,
    preview: marking ? preview : null,
    onPreview: setPreview,
    onComplete,
    onFields: (fields) => setDraft({ scope, fields }),
    open: () => setDraft({ scope, fields: EMPTY_FIELDS }),
    close: () => setDraft(null),
  };
}

export function useManualRequest(run, rev, job, disabled, onQueued, onFailed) {
  const [status, setStatus] = useState(null);
  const inFlight = useRef(false);
  const request = status?.run === run && status?.rev === rev ? status : null;

  useEffect(() => {
    if (request?.pending === "queued" && job?.run === run && job !== request.previousJob && job.status === "error") {
      onFailed(request.selection);
      setStatus({ run, rev, target: request.target, error: "Analysis failed. Try again." });
    }
  }, [request, job, onFailed]);

  async function submit(target, span) {
    if (disabled || inFlight.current || request?.pending) return;
    inFlight.current = true;
    const identity = { run, rev, target };
    setStatus({ ...identity, pending: "sending" });
    const result = await manualRequest(fetch, run, rev, target, span);
    inFlight.current = false;
    if (result.error) setStatus({ ...identity, error: result.error });
    else {
      const selection = onQueued({ manual: result.manual, removed: !span }, rev, run);
      setStatus({ ...identity, pending: "queued", previousJob: job, selection });
    }
  }

  return { request, submit, clearError: () => { if (request?.error) setStatus(null); } };
}
