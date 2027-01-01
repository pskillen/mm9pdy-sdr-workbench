import { useCallback, useLayoutEffect, useState } from "preact/hooks";
import { readSpan, spanFields } from "../manual-keyup-model.js";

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
