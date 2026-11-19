import { computed, signal } from "@preact/signals";

// Results stay put. Result components never read live signals (including state,
// presence, and any future waterfall or on-air signals). Pass immutable
// analysis revision objects as props and append list items by stable id.
export const conn = signal("connecting");
export const serverState = signal({});
export const browserId = signal(null);
export const presence = computed(() => serverState.value.presence?.value.devices ?? []);
export const liveRun = signal(null);
export const onAir = signal(false);
export const waterfallFrames = signal([]);
export const liveKeyups = signal([]);
