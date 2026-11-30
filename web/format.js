// Plain-words formatting shared by the Runs library and Compare. Pure functions, so Node can test them.

// 1536 -> "1.5 KB". Binary steps (1 KB = 1024 bytes), the way the disk cap is counted.
export function formatBytes(bytes) {
  if (bytes == null || Number.isNaN(bytes)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = Math.max(0, bytes);
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  const digits = unit === 0 ? 0 : value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${value.toFixed(digits)} ${units[unit]}`;
}

// 12.94 -> "12.9 s", 754 -> "12:34", 5000 -> "1:23:20".
export function formatLength(seconds) {
  if (seconds == null || Number.isNaN(seconds)) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const whole = Math.round(seconds);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const rest = String(whole % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

// 433400000 -> "433.400 MHz".
export function formatFrequency(hz) {
  return typeof hz === "number" && hz > 0 ? `${(hz / 1e6).toFixed(3)} MHz` : "";
}

// The share of the cap each project uses, as percentages that never add up to more than 100.
export function gaugeShares(byProject, cap) {
  if (!cap || cap <= 0) return [];
  const shares = Object.entries(byProject)
    .filter(([, bytes]) => bytes > 0)
    .map(([project, bytes]) => ({ project, bytes, percent: Math.min(100, (bytes / cap) * 100) }));
  let room = 100;
  for (const share of shares) {
    share.percent = Math.min(share.percent, room);
    room -= share.percent;
  }
  return shares;
}

// "today 03:37", "yesterday 21:10", else "30 Nov 03:37": local time, 24 hours. `now` is a parameter for the tests.
export function friendlyWhen(started, now = new Date()) {
  const date = new Date(started);
  if (started == null || Number.isNaN(date.getTime())) return "—";
  const time = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
  const midnight = (value) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const days = Math.round((midnight(now) - midnight(date)) / 864e5);
  if (days === 0) return `today ${time}`;
  if (days === 1) return `yesterday ${time}`;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${date.getDate()} ${months[date.getMonth()]} ${time}`;
}
