// A weak 5RM check is a warning, including the associated OK value.
export function textCardValue(name, value, values, analyser) {
  if (analyser === "text5rm" && values?.text5rm_weak === true && value === true) {
    if (name === "text5rm_ok") return { label: "ok (weak)", className: "badge badge-warn" };
    if (name === "text5rm_weak") return { label: "weak", className: "badge badge-warn" };
  }
  return null;
}
